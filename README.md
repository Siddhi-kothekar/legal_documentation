# OCR Document Search & Classification Application

This application allows users to search through handwritten images using text keywords and automatically classify documents by their type and aspects. It uses EasyOCR/PyTesseract for text recognition and provides both a GUI and web interface for uploading, searching, and classifying documents.

## Features

- **Text Extraction**: Extracts text from images with high accuracy
- **Document Classification**: Automatically identifies document types (Fire Incident Reports, Investigation Reports, Accidents, etc.)
- **Aspect Detection**: Detects key aspects like accidents, fires, fatalities, property damage, etc.
- **Intelligent Search**: Fuzzy matching and substring search for better results
- **Document Analysis**: Extracts legal terms, case information, and document summaries

## Setup

1. Install the required dependencies:

```bash
pip install -r requirements.txt
```

2. Train the model (optional):

```bash
python train_model.py
```

3. Run the GUI application:

```bash
python gui.py
```

## Usage

### GUI Mode (PyQt5)
```bash
python gui.py
```

1. Click "Upload Images" to select documents
2. Enter keywords in the search bar
3. Click "Search" to find matching documents
4. Results show highlighted matches in a grid

### Web Mode (Flask)
```bash
python app_simple.py  # Uses PyTesseract
# or
python app.py  # Uses EasyOCR
```

1. Navigate to http://localhost:5000
2. Upload documents
3. Search by keywords
4. View classified documents with aspect information

### Document Classification API
```bash
# Get classification for a specific document
GET /classify_document/<filename>

# Example response:
{
    "document_type": "Judgment/Order",
    "report_type": "Fire Incident Report",
    "incident_aspects": ["fire", "accident", "investigation"],
    "legal_terms": ["injunction", "compensation"],
    "summary": "..."
}
```

## Dataset Structure

The training data should be organized as follows:

- `train/` directory containing pairs of files:
  - `*.jpg` - Handwritten image files
  - `*.txt` - Corresponding text files containing the ground truth text

## Notes

- The application uses EasyOCR for text recognition
- Images are processed when uploaded and their text content is stored in memory
- Searches are case-insensitive
- The GUI displays matching images in a scrollable grid
