from flask import Flask, render_template, request, jsonify, send_from_directory
import os
import cv2
import numpy as np
import pytesseract
from difflib import SequenceMatcher
import json
from werkzeug.utils import secure_filename
import glob
import time
import sqlite3
import hashlib
import sys
import re
from legal_parser import LegalDocumentParser

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

# Create upload folder if it doesn't exist
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# Initialize database
def init_db():
    conn = sqlite3.connect('ocr_database.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS processed_images
                 (filename TEXT PRIMARY KEY,
                  file_hash TEXT,
                  text_data TEXT,
                  boxes TEXT,
                  words TEXT,
                  processed_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.commit()
    conn.close()

# Initialize database on startup
init_db()

# Initialize legal document parser
legal_parser = LegalDocumentParser()

# Store processed images and their data
images_data = {}

def get_file_hash(filepath):
    """Calculate MD5 hash of a file"""
    with open(filepath, 'rb') as f:
        return hashlib.md5(f.read()).hexdigest()

def get_cached_result(filepath):
    """Get cached OCR result if available"""
    conn = sqlite3.connect('ocr_database.db')
    c = conn.cursor()
    
    file_hash = get_file_hash(filepath)
    c.execute('''SELECT text_data, boxes, words FROM processed_images 
                 WHERE filename = ? AND file_hash = ?''', 
             (os.path.basename(filepath), file_hash))
    
    result = c.fetchone()
    conn.close()
    
    if result:
        return {
            'text': result[0],
            'boxes': json.loads(result[1]),
            'words': json.loads(result[2])
        }
    return None

def cache_result(filepath, result):
    """Cache OCR result"""
    conn = sqlite3.connect('ocr_database.db')
    c = conn.cursor()
    
    file_hash = get_file_hash(filepath)
    
    # Convert NumPy types to Python native types
    boxes = [[[int(x) for x in point] for point in box] for box in result['boxes']]
    words = [str(word) for word in result['words']]
    text = str(result['text'])
    
    c.execute('''INSERT OR REPLACE INTO processed_images 
                 (filename, file_hash, text_data, boxes, words)
                 VALUES (?, ?, ?, ?, ?)''',
             (os.path.basename(filepath), file_hash, text,
              json.dumps(boxes), json.dumps(words)))
    
    conn.commit()
    conn.close()

def deskew_image(image):
    """Correct skew in the image"""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = cv2.bitwise_not(gray)
    coords = np.column_stack(np.where(gray > 0))
    angle = cv2.minAreaRect(coords)[-1]
    if angle < -45:
        angle = 90 + angle
    (h, w) = image.shape[:2]
    center = (w // 2, h // 2)
    M = cv2.getRotationMatrix2D(center, angle, 1.0)
    rotated = cv2.warpAffine(image, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return rotated

def remove_lines(image):
    """Remove horizontal and vertical lines"""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]

    # Remove horizontal lines
    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (40, 1))
    remove_horizontal = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, horizontal_kernel, iterations=2)
    cnts = cv2.findContours(remove_horizontal, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnts = cnts[0] if len(cnts) == 2 else cnts[1]
    for c in cnts:
        cv2.drawContours(thresh, [c], -1, (0,0,0), 2)

    # Remove vertical lines
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 40))
    remove_vertical = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, vertical_kernel, iterations=2)
    cnts = cv2.findContours(remove_vertical, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnts = cnts[0] if len(cnts) == 2 else cnts[1]
    for c in cnts:
        cv2.drawContours(thresh, [c], -1, (0,0,0), 2)

    # Invert and convert back to BGR
    result = cv2.bitwise_not(thresh)
    return cv2.cvtColor(result, cv2.COLOR_GRAY2BGR)

def preprocess_image(image):
    """Enhanced image preprocessing - copied from original working app.py"""
    # Convert to grayscale
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    
    # Deskew the image
    deskewed = deskew_image(image)
    
    # Remove lines
    no_lines = remove_lines(deskewed)
    
    # Apply bilateral filter to preserve edges while reducing noise
    blurred = cv2.bilateralFilter(gray, 9, 75, 75)
    
    # Apply multiple adaptive thresholding
    thresh1 = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                  cv2.THRESH_BINARY, 11, 2)
    thresh2 = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                  cv2.THRESH_BINARY, 21, 4)
    thresh3 = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_MEAN_C, 
                                  cv2.THRESH_BINARY, 11, 2)
    
    # Combine thresholded images
    combined = cv2.bitwise_and(thresh1, thresh2)
    combined = cv2.bitwise_and(combined, thresh3)
    
    # Apply morphological operations
    kernel = np.ones((2,2), np.uint8)
    opening = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel, iterations=1)
    closing = cv2.morphologyEx(opening, cv2.MORPH_CLOSE, kernel, iterations=1)
    
    # Apply CLAHE
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8,8))
    enhanced = clahe.apply(closing)
    
    # Apply sharpening
    kernel_sharp = np.array([[-1,-1,-1], [-1,9,-1], [-1,-1,-1]])
    sharpened = cv2.filter2D(enhanced, -1, kernel_sharp)
    
    # Apply noise reduction
    denoised = cv2.fastNlMeansDenoising(sharpened)
    
    return cv2.cvtColor(denoised, cv2.COLOR_GRAY2BGR)

def correct_ocr_errors(text):
    """Correct common OCR errors using dictionary and context"""
    corrections = {
        'teh': 'the',
        'adn': 'and',
        'th e': 'the',
        't he': 'the',
        'wi th': 'with',
        'wit h': 'with',
        'fo r': 'for',
        'f or': 'for',
        'yo u': 'you',
        'y ou': 'you',
        'tha t': 'that',
        'th at': 'that',
        'hav e': 'have',
        'ha ve': 'have',
        'thi s': 'this',
        'th is': 'this',
        'fro m': 'from',
        'fr om': 'from',
        'whic h': 'which',
        'whi ch': 'which',
        'woul d': 'would',
        'wou ld': 'would',
        'shoul d': 'should',
        'sho uld': 'should',
        'coul d': 'could',
        'co uld': 'could'
    }
    
    for wrong, right in corrections.items():
        text = text.replace(wrong, right)
    
    return text

def process_image(filepath):
    """Process an image and extract text - adapted from original working app.py"""
    image = cv2.imread(filepath)
    if image is None:
        raise ValueError("Error reading image")

    # Resize if needed
    height, width = image.shape[:2]
    if width > 2000 or height > 2000:
        scale = min(2000/width, 2000/height)
        image = cv2.resize(image, None, fx=scale, fy=scale)
    elif width < 300 or height < 300:
        scale = max(300/width, 300/height)
        image = cv2.resize(image, None, fx=scale, fy=scale)

    # Try multiple preprocessing methods
    processed_images = []
    processed_images.append(preprocess_image(image))
    
    # Try with different contrast adjustments
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
    enhanced = clahe.apply(gray)
    processed_images.append(cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR))

    # Combine results from all processed images
    all_results = []
    for processed_image in processed_images:
        temp_path = f"temp_processed_{os.path.basename(filepath)}"
        cv2.imwrite(temp_path, processed_image)

        # Try multiple PyTesseract configurations
        for config in [
            '--psm 6',  # Uniform block of text
            '--psm 3',  # Fully automatic page segmentation
            '--psm 4',  # Assume a single column of text
            '--psm 11', # Sparse text
            '--psm 12', # Sparse text with OSD
        ]:
            try:
                # Get text using pytesseract
                text = pytesseract.image_to_string(processed_image, config=config)
                
                # Get detailed data for bounding boxes
                data = pytesseract.image_to_data(processed_image, config=config, output_type=pytesseract.Output.DICT)
                
                # Extract words and boxes
                words = []
                boxes = []
                for i in range(len(data['text'])):
                    word_text = data['text'][i].strip()
                    conf = int(data['conf'][i])
                    
                    if word_text and conf > 30:
                        words.append(word_text)
                        x, y, w, h = data['left'][i], data['top'][i], data['width'][i], data['height'][i]
                        box = [[x, y], [x+w, y], [x+w, y+h], [x, y+h]]
                        boxes.append(box)
                
                if text.strip():
                    all_results.append({
                        'text': text,
                        'words': words,
                        'boxes': boxes,
                        'config': config
                    })
                    
            except Exception as e:
                print(f"Error with OCR config {config}: {str(e)}")

        os.remove(temp_path)

    # Clean up and merge results
    words = []
    boxes = []
    seen_texts = set()
    
    print("\n" + "="*50)
    print(f"Processing image: {os.path.basename(filepath)}")
    print("="*50)
    
    for result in all_results:
        text = result['text'].strip()
        # Remove special characters and normalize spaces
        text = ' '.join(text.split())
        text = text.replace('_', ' ')
        text = text.replace('-', ' ')
        
        # Apply OCR error correction
        text = correct_ocr_errors(text)
        
        if text and text not in seen_texts:
            seen_texts.add(text)
            words.extend(result['words'])
            boxes.extend(result['boxes'])
            print(f"Extracted text: {text[:100]}...")

    # Join words with spaces and clean up
    text = ' '.join(words)
    text = ' '.join(text.split())  # Normalize spaces
    
    print("\nFull extracted text:")
    print("-"*50)
    print(text[:1000] + "..." if len(text) > 1000 else text)
    print(f"Total length: {len(text)} characters")
    print("-"*50 + "\n")

    return {
        'text': text.lower(),
        'boxes': boxes,
        'words': words
    }

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    
    if file:
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        try:
            # Check if we have a cached result
            cached_result = get_cached_result(filepath)
            if cached_result:
                print(f"Using cached result for {filename}")
                images_data[filepath] = cached_result
                
                # Get classification information from cached data
                cached_text = cached_result.get('text', '')
                doc_summary = legal_parser.get_document_summary(cached_text)
                
                # Debug output
                print(f"Classification for {filename}:")
                print(f"  Document Type: {doc_summary['document_type']}")
                print(f"  Report Type: {doc_summary['report_type']}")
                print(f"  Incident Aspects: {doc_summary['incident_aspects']}")
                print(f"  Legal Terms: {doc_summary['legal_terms']}")
                print(f"  Applicable Acts: {doc_summary['applicable_provisions'].get('acts', [])}")
                print(f"  Applicable Sections: {doc_summary['applicable_provisions'].get('sections', [])}")
                print(f"  Applicable Articles: {doc_summary['applicable_provisions'].get('articles', [])}")
                
                response_data = {
                    'message': 'Image processed successfully (from cache)',
                    'filename': filename,
                    'document_type': doc_summary['document_type'],
                    'report_type': doc_summary['report_type'],
                    'incident_aspects': doc_summary['incident_aspects'],
                    'legal_terms': doc_summary['legal_terms'],
                    'applicable_provisions': doc_summary['applicable_provisions']
                }
                print(f"Sending response: {response_data}")
                
                return jsonify(response_data)
            
            # Process the image if not cached
            result = process_image(filepath)
            
            # Cache the result
            cache_result(filepath, result)
            
            # Store the results
            images_data[filepath] = result
            
            # Get classification information
            doc_summary = legal_parser.get_document_summary(result['text'])
            
            return jsonify({
                'message': 'Image processed successfully',
                'filename': filename,
                'document_type': doc_summary['document_type'],
                'report_type': doc_summary['report_type'],
                'incident_aspects': doc_summary['incident_aspects'],
                'legal_terms': doc_summary['legal_terms'],
                'applicable_provisions': doc_summary['applicable_provisions']
            })
        except Exception as e:
            return jsonify({'error': str(e)}), 500

def similar(a, b):
    """Calculate similarity between two strings"""
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()

def is_keyword_match(keyword, word):
    """Check if keyword matches word with fuzzy matching"""
    keyword = keyword.lower().strip()
    word = word.lower().strip()
    
    # Exact match
    if keyword == word:
        return True
    
    # Substring match for longer keywords
    if len(keyword) >= 4 and keyword in word:
        return True
    
    # Fuzzy match for similar length words
    if abs(len(keyword) - len(word)) <= 2:
        return similar(keyword, word) >= 0.7
    
    return False

def search_db_for_keyword(keyword):
    """Search database for keyword matches"""
    conn = sqlite3.connect('ocr_database.db')
    c = conn.cursor()
    keyword = keyword.lower()
    matches = []
    
    c.execute('SELECT filename, text_data, boxes, words FROM processed_images')
    for filename, text_data, boxes_json, words_json in c.fetchall():
        text = text_data.lower()
        boxes = json.loads(boxes_json)
        words = json.loads(words_json)
        found = False
        
        # Check full text
        if keyword in text:
            found = True
        
        # Check individual words
        for word in words:
            if is_keyword_match(keyword, word):
                found = True
                break
        
        if found:
            matches.append({
                'filename': filename,
                'text': text,
                'boxes': boxes,
                'words': words
            })
    
    conn.close()
    return matches

def safe_keyword_for_filename(keyword):
    """Make keyword safe for filename"""
    return re.sub(r'[^a-zA-Z0-9]', '', keyword.lower())

@app.route('/search', methods=['POST'])
def search():
    keyword = request.json.get('keyword', '').strip().lower()
    if not keyword:
        return jsonify({'error': 'Please enter a search keyword'}), 400
    
    try:
        matching_images = []
        matches = search_db_for_keyword(keyword)
        safe_kw = safe_keyword_for_filename(keyword)
        
        for match in matches:
            image_path = os.path.join(app.config['UPLOAD_FOLDER'], match['filename'])
            if not os.path.exists(image_path):
                continue
            
            # Create a simple highlighted image
            image = cv2.imread(image_path)
            highlighted_image = highlight_text(image, match['boxes'], match['words'], keyword)
            highlighted_name = f"highlighted_{os.path.splitext(match['filename'])[0]}_{safe_kw}.jpg"
            highlighted_path = os.path.join(app.config['UPLOAD_FOLDER'], highlighted_name)
            cv2.imwrite(highlighted_path, highlighted_image)
            
            # Get legal analysis if available
            legal_analysis = None
            formatted_legal_analysis = None
            
            conn = sqlite3.connect('ocr_database.db')
            c = conn.cursor()
            c.execute('''SELECT legal_analysis FROM processed_images 
                         WHERE filename = ? AND legal_analysis IS NOT NULL''', (match['filename'],))
            legal_result = c.fetchone()
            conn.close()
            
            if legal_result:
                legal_analysis = json.loads(legal_result[0])
                formatted_legal_analysis = legal_parser.format_legal_analysis(legal_analysis)
            
            matching_images.append({
                'filename': match['filename'],
                'highlighted_image': highlighted_name,
                'legal_analysis': legal_analysis,
                'formatted_legal_analysis': formatted_legal_analysis
            })
        
        if not matching_images:
            return jsonify({
                'message': 'No matching images found',
                'results': []
            })
        
        return jsonify({
            'message': f'Found {len(matching_images)} matching images',
            'results': matching_images
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/analyze_legal', methods=['POST'])
def analyze_legal_document():
    """Analyze uploaded document for legal information"""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    
    if file:
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        try:
            # Process the image to extract text
            result = process_image(filepath)
            extracted_text = result['text']
            
            # Perform legal analysis
            legal_analysis = legal_parser.extract_legal_analysis(extracted_text)
            
            # Format the analysis for display
            formatted_analysis = legal_parser.format_legal_analysis(legal_analysis)
            
            # Get document classification
            doc_summary = legal_parser.get_document_summary(extracted_text)
            
            # Store the legal analysis in database
            conn = sqlite3.connect('ocr_database.db')
            c = conn.cursor()
            
            # Add legal analysis column if it doesn't exist
            try:
                c.execute('ALTER TABLE processed_images ADD COLUMN legal_analysis TEXT')
            except sqlite3.OperationalError:
                pass  # Column already exists
            
            file_hash = get_file_hash(filepath)
            c.execute('''UPDATE processed_images 
                         SET legal_analysis = ? 
                         WHERE filename = ? AND file_hash = ?''',
                     (json.dumps(legal_analysis), filename, file_hash))
            
            conn.commit()
            conn.close()
            
            return jsonify({
                'message': 'Legal document analyzed successfully',
                'filename': filename,
                'extracted_text': extracted_text,
                'legal_analysis': legal_analysis,
                'formatted_analysis': formatted_analysis,
                'document_type': doc_summary['document_type'],
                'report_type': doc_summary['report_type'],
                'incident_aspects': doc_summary['incident_aspects'],
                'legal_terms': doc_summary['legal_terms'],
                'applicable_provisions': doc_summary['applicable_provisions']
            })
            
        except Exception as e:
            return jsonify({'error': str(e)}), 500

@app.route('/search_legal', methods=['POST'])
def search_legal_documents():
    """Search for legal documents by case type, sections, or legal terms"""
    data = request.get_json()
    search_type = data.get('search_type', 'all')  # 'case_type', 'sections', 'terms', 'all'
    search_query = data.get('query', '').strip().lower()
    
    if not search_query:
        return jsonify({'error': 'Please enter a search query'}), 400
    
    try:
        conn = sqlite3.connect('ocr_database.db')
        c = conn.cursor()
        
        # Get all documents with legal analysis
        c.execute('''SELECT filename, text_data, legal_analysis FROM processed_images 
                     WHERE legal_analysis IS NOT NULL''')
        
        matching_documents = []
        
        for filename, text_data, legal_analysis_json in c.fetchall():
            if not legal_analysis_json:
                continue
                
            legal_analysis = json.loads(legal_analysis_json)
            text = text_data.lower()
            
            match_found = False
            
            if search_type == 'all' or search_type == 'case_type':
                # Search in case type
                if search_query in legal_analysis.get('case_information', {}).get('case_type', '').lower():
                    match_found = True
            
            if search_type == 'all' or search_type == 'sections':
                # Search in legal sections
                for act, sections in legal_analysis.get('legal_sections', {}).items():
                    if any(search_query in str(section).lower() for section in sections):
                        match_found = True
                        break
            
            if search_type == 'all' or search_type == 'terms':
                # Search in key legal terms
                if any(search_query in term.lower() for term in legal_analysis.get('key_legal_terms', [])):
                    match_found = True
            
            if search_type == 'all':
                # Search in full text
                if search_query in text:
                    match_found = True
            
            if match_found:
                matching_documents.append({
                    'filename': filename,
                    'legal_analysis': legal_analysis,
                    'formatted_analysis': legal_parser.format_legal_analysis(legal_analysis)
                })
        
        conn.close()
        
        return jsonify({
            'message': f'Found {len(matching_documents)} matching legal documents',
            'results': matching_documents,
            'search_type': search_type,
            'query': search_query
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/legal_summary/<filename>')
def get_legal_summary(filename):
    """Get detailed legal summary for a specific document"""
    try:
        conn = sqlite3.connect('ocr_database.db')
        c = conn.cursor()
        
        c.execute('''SELECT legal_analysis FROM processed_images 
                     WHERE filename = ? AND legal_analysis IS NOT NULL''', (filename,))
        
        result = c.fetchone()
        conn.close()
        
        if result:
            legal_analysis = json.loads(result[0])
            return jsonify({
                'filename': filename,
                'legal_analysis': legal_analysis,
                'formatted_analysis': legal_parser.format_legal_analysis(legal_analysis)
            })
        else:
            return jsonify({'error': 'Legal analysis not found for this document'}), 404
            
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/reprocess/<filename>', methods=['POST'])
def reprocess_document(filename):
    """Force reprocessing of a document (clears cache and reprocesses)"""
    try:
        # Remove from cache
        conn = sqlite3.connect('ocr_database.db')
        c = conn.cursor()
        c.execute('DELETE FROM processed_images WHERE filename = ?', (filename,))
        conn.commit()
        conn.close()
        
        # Find the file and reprocess
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        if not os.path.exists(filepath):
            return jsonify({'error': 'File not found'}), 404
        
        # Process the image with new improved OCR
        result = process_image(filepath)
        
        # Cache the new result
        cache_result(filepath, result)
        
        # Store the results
        images_data[filepath] = result
        
        return jsonify({
            'message': f'Document {filename} reprocessed successfully',
            'filename': filename,
            'text_length': len(result['text'])
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/classify_document/<filename>', methods=['GET'])
def classify_document(filename):
    """Classify a document and extract its aspects"""
    try:
        # Get the text from database
        conn = sqlite3.connect('ocr_database.db')
        c = conn.cursor()
        c.execute('SELECT text_data FROM processed_images WHERE filename = ?', (filename,))
        result = c.fetchone()
        conn.close()
        
        if not result:
            return jsonify({'error': 'Document not found'}), 404
        
        text = result[0]
        
        # Get document summary
        doc_summary = legal_parser.get_document_summary(text)
        
        return jsonify({
            'filename': filename,
            'document_type': doc_summary['document_type'],
            'report_type': doc_summary['report_type'],
            'incident_aspects': doc_summary['incident_aspects'],
            'legal_terms': doc_summary['legal_terms'],
            'applicable_provisions': doc_summary['applicable_provisions']
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def highlight_text(image, text_boxes, words, keyword):
    """Highlight matching text in image"""
    overlay = image.copy()
    
    for word, box in zip(words, text_boxes):
        if is_keyword_match(keyword, word) and box:
            # Convert box to numpy array
            box = np.array(box).astype(np.int32)
            # Fill the box with yellow color
            cv2.fillPoly(overlay, [box], (0, 255, 255))
    
    # Blend the overlay with the original image
    highlighted = cv2.addWeighted(overlay, 0.3, image, 0.7, 0)
    return highlighted

if __name__ == '__main__':
    print("Starting OCR Application with PyTesseract...")
    print("Make sure Tesseract is installed on your system!")
    app.run(debug=True, host='0.0.0.0', port=5000)

