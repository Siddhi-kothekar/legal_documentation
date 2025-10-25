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

def preprocess_image(image):
    """Enhanced image preprocessing for better OCR"""
    # Convert to grayscale
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    
    # Apply bilateral filter to preserve edges while reducing noise
    blurred = cv2.bilateralFilter(gray, 9, 75, 75)
    
    # Apply adaptive thresholding
    thresh = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                  cv2.THRESH_BINARY, 11, 2)
    
    # Apply morphological operations
    kernel = np.ones((2,2), np.uint8)
    opening = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel, iterations=1)
    closing = cv2.morphologyEx(opening, cv2.MORPH_CLOSE, kernel, iterations=1)
    
    return closing

def process_image(filepath):
    """Process an image and extract text using pytesseract"""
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

    # Preprocess the image
    processed_image = preprocess_image(image)
    
    # Get text using pytesseract
    try:
        # Get detailed data including bounding boxes
        data = pytesseract.image_to_data(processed_image, output_type=pytesseract.Output.DICT)
        
        # Extract text and bounding boxes
        words = []
        boxes = []
        confidences = []
        
        for i in range(len(data['text'])):
            text = data['text'][i].strip()
            conf = int(data['conf'][i])
            
            # Only include text with reasonable confidence
            if text and conf > 30:
                words.append(text)
                x, y, w, h = data['left'][i], data['top'][i], data['width'][i], data['height'][i]
                # Create box coordinates (top-left, top-right, bottom-right, bottom-left)
                box = [[x, y], [x+w, y], [x+w, y+h], [x, y+h]]
                boxes.append(box)
                confidences.append(conf)
        
        # Join words with spaces
        text = ' '.join(words)
        text = ' '.join(text.split())  # Normalize spaces
        
        print(f"\nExtracted text from {os.path.basename(filepath)}:")
        print("-" * 50)
        print(text)
        print("-" * 50)
        
        return {
            'text': text.lower(),
            'boxes': boxes,
            'words': words
        }
        
    except Exception as e:
        print(f"Error in OCR processing: {str(e)}")
        # Fallback to simple text extraction
        text = pytesseract.image_to_string(processed_image)
        return {
            'text': text.lower(),
            'boxes': [],
            'words': text.split()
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
                return jsonify({
                    'message': 'Image processed successfully (from cache)',
                    'filename': filename
                })
            
            # Process the image if not cached
            result = process_image(filepath)
            
            # Cache the result
            cache_result(filepath, result)
            
            # Store the results
            images_data[filepath] = result
            
            return jsonify({
                'message': 'Image processed successfully',
                'filename': filename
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
            
            matching_images.append({
                'filename': match['filename'],
                'highlighted_image': highlighted_name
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
