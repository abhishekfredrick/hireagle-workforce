"""
File Service — Handles file upload/save and text extraction from PDF/DOCX.
"""
import os
import uuid
import pdfplumber
from django.utils.text import get_valid_filename
from docx import Document
from django.conf import settings


class FileService:
    @staticmethod
    def save_file(file, subfolder='misc'):
        """
        Save uploaded file to server storage.
        Works with both Django UploadedFile and Werkzeug FileStorage.
        Returns: Tuple (file_path, file_name, file_extension)
        """
        if not file:
            raise ValueError("No file provided")

        # Get filename — handle both Django and Werkzeug file objects
        original_name = getattr(file, 'name', None) or getattr(file, 'filename', '')
        filename = get_valid_filename(original_name)
        file_ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''

        if file_ext not in settings.ALLOWED_EXTENSIONS:
            raise ValueError(f"File extension '{file_ext}' not allowed")

        # Create unique filename
        unique_filename = f"{uuid.uuid4().hex}_{filename}"

        # Ensure upload dir exists
        upload_dir = os.path.join(str(settings.MEDIA_ROOT), subfolder)
        os.makedirs(upload_dir, exist_ok=True)

        file_path = os.path.join(upload_dir, unique_filename)

        # Write file — handle Django UploadedFile (chunks) vs regular file
        if hasattr(file, 'chunks'):
            with open(file_path, 'wb') as dest:
                for chunk in file.chunks():
                    dest.write(chunk)
        elif hasattr(file, 'save'):
            file.save(file_path)
        else:
            with open(file_path, 'wb') as dest:
                dest.write(file.read())

        return file_path, filename, file_ext

    @staticmethod
    def extract_text(file_path):
        """Extract text from PDF or DOCX file."""
        ext = file_path.split('.')[-1].lower()

        if ext == 'pdf':
            return FileService._extract_from_pdf(file_path)
        elif ext in ['doc', 'docx']:
            return FileService._extract_from_docx(file_path)
        else:
            raise ValueError(f"Unsupported file type for text extraction: {ext}")

    @staticmethod
    def _extract_from_pdf(file_path):
        text = ""
        try:
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    extracted = page.extract_text()
                    if extracted:
                        text += extracted + "\n"
        except Exception as e:
            raise ValueError(f"Error reading PDF: {str(e)}")

        return text.strip()

    @staticmethod
    def _extract_from_docx(file_path):
        """Extract text from DOCX including paragraphs, tables, and text boxes."""
        text = ""
        try:
            doc = Document(file_path)

            # 1. Paragraphs
            for paragraph in doc.paragraphs:
                if paragraph.text.strip():
                    text += paragraph.text + "\n"

            # 2. Tables (many resumes use table-based layouts)
            for table in doc.tables:
                for row in table.rows:
                    row_data = [cell.text.strip() for cell in row.cells]
                    # Deduplicate merged cells
                    deduped = []
                    for d in row_data:
                        if d and (not deduped or d != deduped[-1]):
                            deduped.append(d)
                    line = " | ".join(deduped)
                    if line.strip():
                        text += line + "\n"

            # 3. Text boxes (modern templates use these for sidebars)
            WORDML_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
            for txbx in doc.element.iter(f'{{{WORDML_NS}}}txbxContent'):
                for p in txbx.iter(f'{{{WORDML_NS}}}p'):
                    t_texts = [t.text for t in p.iter(f'{{{WORDML_NS}}}t') if t.text]
                    line = "".join(t_texts)
                    if line.strip():
                        text += line + "\n"

        except Exception as e:
            raise ValueError(f"Error reading DOCX: {str(e)}")

        return text.strip()
