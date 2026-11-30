"""
Gmail API ingestion client for fetching invoice emails.
Supports label-based filtering and push notifications.
"""

import os
import base64
import logging
from datetime import datetime, timedelta
from typing import List, Optional, Iterator
from dataclasses import dataclass
from email.message import EmailMessage
from email.parser import BytesParser

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

logger = logging.getLogger(__name__)

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly', 'https://www.googleapis.com/auth/gmail.modify']
LABEL_INVOICE = 'INVOICE'  # Label to filter for invoices
LABEL_PROCESSED = 'PROCESSED'  # Label to mark processed


@dataclass
class EmailDocument:
    """Represents an email with attachments ready for processing."""
    message_id: str
    thread_id: str
    subject: str
    sender: str
    received_at: datetime
    body_text: str
    body_html: str
    attachments: List['Attachment']
    labels: List[str]


@dataclass
class Attachment:
    """Email attachment metadata and content."""
    attachment_id: str
    filename: str
    mime_type: str
    size: int
    content: bytes


class GmailClient:
    """
    Gmail API client for invoice ingestion.
    """

    def __init__(
        self,
        credentials_path: str = 'credentials.json',
        token_path: str = 'token.json',
        invoice_label: str = LABEL_INVOICE,
        processed_label: str = LABEL_PROCESSED
    ):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.invoice_label = invoice_label
        self.processed_label = processed_label
        self.service = None
        self._label_ids = {}

    def authenticate(self) -> None:
        """Authenticate with Gmail API using OAuth2."""
        creds = None

        # Load existing token
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)

        # Refresh or get new credentials
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(self.credentials_path, SCOPES)
                creds = flow.run_local_server(port=0)

            # Save token
            with open(self.token_path, 'w') as token_file:
                token_file.write(creds.to_json())

        self.service = build('gmail', 'v1', credentials=creds)
        self._ensure_labels_exist()

    def _ensure_labels_exist(self) -> None:
        """Create labels if they don't exist."""
        try:
            labels = self.service.users().labels().list(userId='me').execute().get('labels', [])
            label_map = {label['name']: label['id'] for label in labels}

            for label_name in [self.invoice_label, self.processed_label]:
                if label_name not in label_map:
                    label = self.service.users().labels().create(
                        userId='me',
                        body={
                            'name': label_name,
                            'labelListVisibility': 'labelShow',
                            'messageListVisibility': 'show'
                        }
                    ).execute()
                    label_map[label_name] = label['id']
                    logger.info(f"Created label: {label_name}")

            self._label_ids = label_map

        except HttpError as e:
            logger.error(f"Failed to ensure labels: {e}")
            raise

    def fetch_invoice_emails(
        self,
        max_results: int = 50,
        days_back: int = 7,
        query: str = None
    ) -> Iterator[EmailDocument]:
        """
        Fetch emails with invoice label from the last N days.
        """
        if not self.service:
            self.authenticate()

        # Build query
        date_threshold = (datetime.now() - timedelta(days=days_back)).strftime('%Y/%m/%d')
        query_parts = [
            f'label:{self.invoice_label}',
            f'after:{date_threshold}',
            '-label:' + self.processed_label  # Exclude already processed
        ]
        if query:
            query_parts.append(query)

        full_query = ' '.join(query_parts)

        try:
            # List messages
            results = self.service.users().messages().list(
                userId='me',
                q=full_query,
                maxResults=max_results
            ).execute()

            messages = results.get('messages', [])

            for msg in messages:
                email_doc = self._get_email_document(msg['id'])
                if email_doc:
                    yield email_doc

        except HttpError as e:
            logger.error(f"Gmail API error: {e}")
            raise

    def _get_email_document(self, message_id: str) -> Optional[EmailDocument]:
        """Fetch full email message and parse attachments."""
        try:
            message = self.service.users().messages().get(
                userId='me',
                id=message_id,
                format='raw'
            ).execute()

            # Parse raw email
            raw_data = base64.urlsafe_b64decode(message['raw'].encode('ASCII'))
            email_msg = BytesParser().parsebytes(raw_data)

            # Extract headers
            subject = email_msg.get('Subject', '')
            sender = email_msg.get('From', '')
            date_str = email_msg.get('Date', '')

            # Parse date
            received_at = self._parse_email_date(date_str)

            # Extract body
            body_text, body_html = self._extract_body(email_msg)

            # Extract attachments
            attachments = self._extract_attachments(message_id, email_msg)

            # Get labels
            labels = message.get('labelIds', [])

            return EmailDocument(
                message_id=message_id,
                thread_id=message.get('threadId', ''),
                subject=subject,
                sender=sender,
                received_at=received_at,
                body_text=body_text,
                body_html=body_html,
                attachments=attachments,
                labels=labels
            )

        except Exception as e:
            logger.error(f"Failed to parse email {message_id}: {e}")
            return None

    def _parse_email_date(self, date_str: str) -> datetime:
        """Parse email date header to datetime."""
        from email.utils import parsedate_to_datetime
        try:
            return parsedate_to_datetime(date_str)
        except Exception:
            return datetime.now()

    def _extract_body(self, email_msg: EmailMessage) -> tuple[str, str]:
        """Extract text and HTML body from email."""
        body_text = ""
        body_html = ""

        if email_msg.is_multipart():
            for part in email_msg.walk():
                content_type = part.get_content_type()
                payload = part.get_payload(decode=True)

                if payload:
                    if content_type == 'text/plain':
                        body_text += payload.decode('utf-8', errors='ignore')
                    elif content_type == 'text/html':
                        body_html += payload.decode('utf-8', errors='ignore')
        else:
            payload = email_msg.get_payload(decode=True)
            if payload:
                content_type = email_msg.get_content_type()
                if content_type == 'text/plain':
                    body_text = payload.decode('utf-8', errors='ignore')
                elif content_type == 'text/html':
                    body_html = payload.decode('utf-8', errors='ignore')

        return body_text, body_html

    def _extract_attachments(self, message_id: str, email_msg: EmailMessage) -> List[Attachment]:
        """Extract attachments from email."""
        attachments = []

        if email_msg.is_multipart():
            for part in email_msg.walk():
                if part.get_content_disposition() == 'attachment':
                    filename = part.get_filename()
                    if filename:
                        content = part.get_payload(decode=True)
                        if content:
                            attachments.append(Attachment(
                                attachment_id=f"{message_id}_{filename}",
                                filename=filename,
                                mime_type=part.get_content_type(),
                                size=len(content),
                                content=content
                            ))

        return attachments

    def mark_as_processed(self, message_id: str) -> bool:
        """Add processed label and remove invoice label."""
        try:
            self.service.users().messages().modify(
                userId='me',
                id=message_id,
                body={
                    'addLabelIds': [self._label_ids.get(self.processed_label)],
                    'removeLabelIds': [self._label_ids.get(self.invoice_label)]
                }
            ).execute()
            return True
        except HttpError as e:
            logger.error(f"Failed to mark message as processed: {e}")
            return False

    def get_attachment_content(self, message_id: str, attachment_id: str) -> bytes:
        """Fetch attachment content by ID."""
        try:
            attachment = self.service.users().messages().attachments().get(
                userId='me',
                messageId=message_id,
                id=attachment_id
            ).execute()

            data = attachment['data']
            return base64.urlsafe_b64decode(data.encode('ASCII'))

        except HttpError as e:
            logger.error(f"Failed to fetch attachment: {e}")
            raise


class GmailPushWatcher:
    """
    Gmail Push Notifications (webhook) for real-time ingestion.
    Requires: Cloud Pub/Sub topic, domain verification, webhook endpoint.
    """

    def __init__(self, topic_name: str, credentials_path: str = 'credentials.json'):
        self.topic_name = topic_name
        self.credentials_path = credentials_path
        self.service = None

    def setup_watch(self, webhook_url: str) -> dict:
        """Set up Gmail push notifications to a webhook via Pub/Sub."""
        # This requires:
        # 1. Google Cloud project with Pub/Sub API enabled
        # 2. Topic created: projects/{project}/topics/{topic}
        # 3. Service account with pubsub.topics.publish permission
        # 4. Domain verified in Search Console
        # 5. Webhook endpoint that accepts POST with message

        if not self.service:
            # Use service account for watch
            from google.oauth2 import service_account
            creds = service_account.Credentials.from_service_account_file(
                self.credentials_path,
                scopes=['https://www.googleapis.com/auth/gmail.readonly']
            )
            self.service = build('gmail', 'v1', credentials=creds)

        request = {
            'labelIds': [LABEL_INVOICE],
            'topicName': self.topic_name
        }

        try:
            result = self.service.users().watch(userId='me', body=request).execute()
            logger.info(f"Gmail watch established: {result}")
            return result
        except HttpError as e:
            logger.error(f"Failed to set up Gmail watch: {e}")
            raise

    def stop_watch(self) -> None:
        """Stop Gmail push notifications."""
        if self.service:
            try:
                self.service.users().stop(userId='me').execute()
                logger.info("Gmail watch stopped")
            except HttpError as e:
                logger.error(f"Failed to stop watch: {e}")