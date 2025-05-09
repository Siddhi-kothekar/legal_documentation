# Handwritten Text Search Application

This application allows users to search through handwritten images using text keywords. It uses EasyOCR for text recognition and provides a simple GUI interface for uploading and searching images.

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

1. Launch the application using `python gui.py`
2. Click "Upload Images" to select handwritten images you want to search through
3. Enter keywords in the search bar
4. Click "Search" to find images containing the entered text
5. Results will be displayed in a grid below the search bar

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
