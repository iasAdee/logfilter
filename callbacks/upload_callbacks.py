import base64
import io
import zipfile
from pathlib import PurePosixPath

import pandas as pd
import fitz  # PyMuPDF
from dash import html, Input, Output, State


def register_upload_callbacks(app, data_manager):

    def load_bytes(file_bytes, filename):
        """Parse raw bytes into (data, file_type). Raises ValueError if unsupported."""
        name = filename.lower()

        if name.endswith('.csv'):
            return pd.read_csv(io.BytesIO(file_bytes)), 'table'

        if name.endswith('.xlsx'):
            return pd.read_excel(io.BytesIO(file_bytes)), 'table'

        if name.endswith('.xls'):
            df = pd.read_csv(
                io.BytesIO(file_bytes),
                encoding="utf-16",
                sep=None,
                engine="python",
            )
            return df, 'table'

        if name.endswith('.pdf'):
            with fitz.open(stream=file_bytes, filetype='pdf') as doc:
                page_count = doc.page_count
            return {
                "bytes": file_bytes,
                "page_count": page_count,
                "size_bytes": len(file_bytes),
            }, 'pdf'

        raise ValueError("Unsupported file type")

    def store_file(file_bytes, filename, source_zip=None):
        """Parse, cache, and return (message_component, key)."""
        data, file_type = load_bytes(file_bytes, filename)

        metadata = {
            "filename": filename,
            "type": file_type,
            "upload_time": pd.Timestamp.now().isoformat(),
        }
        if source_zip:
            metadata["source_zip"] = source_zip

        if file_type == 'table':
            metadata["rows"] = len(data)
            metadata["columns"] = len(data.columns)
            text = f"Loaded table: {filename} — rows: {metadata['rows']}, columns: {metadata['columns']}"
        else:
            metadata["size_bytes"] = data["size_bytes"]
            metadata["page_count"] = data["page_count"]
            text = f"Loaded PDF: {filename} — pages: {data['page_count']}, size: {data['size_bytes']} bytes"

        key = data_manager.store_data(data, metadata)
        return html.Div([
            text,
            html.Div(f"Cache key: {key}", style={'fontSize': '12px', 'color': 'gray'}),
        ]), key

    def process_zip(file_bytes, zip_name):
        """Extract supported files from a zip, keeping their folder-relative paths."""
        messages, keys = [], []
        supported = ('.csv', '.xls', '.xlsx', '.pdf')

        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            for info in zf.infolist():
                path = PurePosixPath(info.filename)

                # Skip folders, macOS junk, hidden files, unsupported types
                if info.is_dir():
                    continue
                if '__MACOSX' in path.parts or path.name.startswith('.'):
                    continue
                if not path.name.lower().endswith(supported):
                    continue

                relative_name = str(path)   # e.g. "reports/2024/invoice.pdf"
                try:
                    msg, key = store_file(zf.read(info), relative_name, source_zip=zip_name)
                    messages.append(msg)
                    keys.append(key)
                except Exception as e:
                    messages.append(html.Div(f"Error in {relative_name}: {e}", style={'color': 'red'}))

        if not keys:
            messages.append(html.Div(f"No supported files found in {zip_name}", style={'color': 'orange'}))
        return messages, keys

    @app.callback(
        Output('upload-output-message', 'children'),
        Output('uploaded-cache-key', 'data'),
        Input('file-upload', 'contents'),
        State('file-upload', 'filename'),
    )
    def handle_upload(contents_list, filenames):
        if not contents_list:
            return "Kein Dateien upload.", None

        if isinstance(contents_list, str):
            contents_list, filenames = [contents_list], [filenames]

        messages, keys = [], []

        for contents, filename in zip(contents_list, filenames):
            try:
                _, content_string = contents.split(',')
                file_bytes = base64.b64decode(content_string)

                if filename.lower().endswith('.zip'):
                    msgs, ks = process_zip(file_bytes, filename)
                    messages.extend(msgs)
                    keys.extend(ks)
                else:
                    msg, key = store_file(file_bytes, filename)
                    messages.append(msg)
                    keys.append(key)

            except zipfile.BadZipFile:
                messages.append(html.Div(f"{filename} is not a valid zip file", style={'color': 'red'}))
            except ValueError:
                messages.append(html.Div(f"Unsupported file: {filename}", style={'color': 'red'}))
            except Exception as e:
                messages.append(html.Div(f"Error loading {filename}: {e}", style={'color': 'red'}))

        return html.Div(messages), (keys[0] if len(keys) == 1 else keys)