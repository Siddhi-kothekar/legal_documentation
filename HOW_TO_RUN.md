# How to Run the OCR Document Classification Project

## Quick Start Commands

### Option 1: Run Web Application (Recommended)
```bash
python app_simple.py
```
Then open browser: `http://localhost:5000`

### Option 2: Run GUI Application
```bash
python gui.py
```

### Option 3: Test Classification
```bash
python test_classification.py
```

## Expected Output Format

When you upload an image, you'll see:

```
Document Type: FIR
Report Type: General Report  
Incident Aspects: fire
Legal Terms: None
Applicable Acts: Building Safety Act, Fire Services Act, Insurance Act
Applicable Sections: Section 8 - Fire Safety Requirements, Section 304 IPC - Negligence, Section 3 - Duty to Report
Applicable Articles: Article 21 - Right to Life and Safety
```

## How It Works

1. **Upload Image**: Click "Upload and Process"
2. **System Checks Database**: If image exists → return cached classification
3. **If New Image**: Process OCR → Store in database → Return classification
4. **Display Classification**: Shows Document Type, Report Type, Incident Aspects, Legal Terms, Applicable Acts/Sections/Articles

## Features

✅ **No Reprocessing**: Images already in database return instantly  
✅ **Auto Classification**: Automatically detects document aspects  
✅ **Legal Provisions**: Shows applicable acts, sections, and articles  
✅ **Stored in Database**: New images saved for next time  
✅ **Accurate Detection**: Improved aspect detection with scoring system  

## Test with report6.jpg

```bash
# Start the server
python app_simple.py

# Then in browser: http://localhost:5000
# Upload report6.jpg
# You'll see the classification output like test_classification.py
```

## Notes

- **Database location**: `ocr_database.db`
- **Upload folder**: `uploads/`
- **All images stored**: New and existing images both cached
- **Format matches**: Test classification output format




