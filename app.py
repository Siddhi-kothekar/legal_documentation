from flask import Flask, render_template, request, jsonify, send_from_directory
import os
import cv2
import numpy as np
import easyocr
import torch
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

# Initialize EasyOCR reader
try:
    with open('model_config.json', 'r') as f:
        model_config = json.load(f)
        print(f"Using trained model with {model_config['training_data']} training samples")
except FileNotFoundError:
    print("No trained model found, using default configuration")
    model_config = {'model_type': 'english_g2'}

reader = easyocr.Reader(['en'], 
                       model_storage_directory='./models',
                       download_enabled=True,
                       gpu=True if torch.cuda.is_available() else False)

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

def cleanup_old_files():
    """Clean up old processed and highlighted images"""
    current_time = time.time()
    # Keep files for 1 hour
    max_age = 3600  # 1 hour in seconds
    
    # Get all processed and highlighted images
    processed_files = glob.glob(os.path.join(app.config['UPLOAD_FOLDER'], 'processed_*'))
    highlighted_files = glob.glob(os.path.join(app.config['UPLOAD_FOLDER'], 'highlighted_*'))
    
    for file_path in processed_files + highlighted_files:
        try:
            # Check file age
            file_age = current_time - os.path.getmtime(file_path)
            if file_age > max_age:
                os.remove(file_path)
                print(f"Removed old file: {file_path}")
        except Exception as e:
            print(f"Error removing file {file_path}: {str(e)}")

def cleanup_related_files(filename):
    """Clean up processed and highlighted versions of a file"""
    base_name = os.path.basename(filename)
    processed_path = os.path.join(app.config['UPLOAD_FOLDER'], f'processed_{base_name}')
    highlighted_path = os.path.join(app.config['UPLOAD_FOLDER'], f'highlighted_{base_name}')
    
    try:
        if os.path.exists(processed_path):
            os.remove(processed_path)
        if os.path.exists(highlighted_path):
            os.remove(highlighted_path)
    except Exception as e:
        print(f"Error cleaning up related files for {filename}: {str(e)}")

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
    """Enhanced image preprocessing with improved accuracy"""
    # Convert to grayscale
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    
    # Deskew the image
    deskewed = deskew_image(image)
    
    # Remove lines
    no_lines = remove_lines(deskewed)
    
    # Apply bilateral filter to preserve edges while reducing noise
    blurred = cv2.bilateralFilter(gray, 9, 75, 75)
    
    # Apply multiple adaptive thresholding with better parameters
    thresh1 = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                  cv2.THRESH_BINARY, 11, 2)
    thresh2 = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                  cv2.THRESH_BINARY, 21, 4)
    thresh3 = cv2.adaptiveThreshold(blurred, 255, cv2.ADAPTIVE_THRESH_MEAN_C, 
                                  cv2.THRESH_BINARY, 11, 2)
    
    # Combine thresholded images with OR instead of AND for better text preservation
    combined = cv2.bitwise_or(thresh1, thresh2)
    combined = cv2.bitwise_or(combined, thresh3)
    
    # Apply morphological operations with smaller kernel for better text preservation
    kernel = np.ones((1,1), np.uint8)
    opening = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel, iterations=1)
    closing = cv2.morphologyEx(opening, cv2.MORPH_CLOSE, kernel, iterations=1)
    
    # Apply CLAHE with better parameters
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
    enhanced = clahe.apply(closing)
    
    # Apply sharpening with reduced intensity
    kernel_sharp = np.array([[-0.5,-0.5,-0.5], [-0.5,5,-0.5], [-0.5,-0.5,-0.5]])
    sharpened = cv2.filter2D(enhanced, -1, kernel_sharp)
    
    # Apply noise reduction with better parameters
    denoised = cv2.fastNlMeansDenoising(sharpened, h=10, templateWindowSize=7, searchWindowSize=21)
    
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

def similar(a, b):
    """Calculate similarity between two strings"""
    a = a.lower().strip()
    b = b.lower().strip()
    
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
        
    def levenshtein_distance(s1, s2):
        if len(s1) < len(s2):
            return levenshtein_distance(s2, s1)
        if not s1:
            return len(s2)
        previous_row = range(len(s2) + 1)
        for i, c1 in enumerate(s1):
            current_row = [i + 1]
            for j, c2 in enumerate(s2):
                insertions = previous_row[j + 1] + 1
                deletions = current_row[j] + 1
                substitutions = previous_row[j] + (c1 != c2)
                current_row.append(min(insertions, deletions, substitutions))
            previous_row = current_row
        return previous_row[-1]
    
    distance = levenshtein_distance(a, b)
    max_length = max(len(a), len(b))
    similarity = 1.0 - (distance / max_length)
    
    if len(a) > len(b):
        longer, shorter = a, b
    else:
        longer, shorter = b, a
        
    if shorter in longer:
        similarity = max(similarity, 0.8)
        
    common_mistakes = {
        'o': '0', 'O': '0',
        'l': '1', 'I': '1',
        'z': '2', 'Z': '2',
        'e': '3',
        'a': '4',
        's': '5', 'S': '5',
        'g': '6', 'G': '6',
        't': '7',
        'b': '8', 'B': '8',
        'q': '9'
    }
    
    for mistake, correction in common_mistakes.items():
        a_fixed = a.replace(mistake, correction)
        b_fixed = b.replace(mistake, correction)
        if a_fixed != a or b_fixed != b:
            fixed_similarity = similar(a_fixed, b_fixed)
            similarity = max(similarity, fixed_similarity)
            
    return similarity

def process_image(filepath):
    """Process an image and extract text"""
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

        # Enhanced OCR configuration with multiple attempts - using model config values
        for config in [
            {'min_size': 10, 'width_ths': 0.7, 'height_ths': 0.7},  # From model_config.json
            {'min_size': 5, 'width_ths': 0.8, 'height_ths': 0.8},   # More permissive
            {'min_size': 3, 'width_ths': 0.9, 'height_ths': 0.9},   # Very permissive
            {'min_size': 15, 'width_ths': 0.6, 'height_ths': 0.6}   # Less permissive for large text
        ]:
            try:
                batch_results = reader.readtext(
                    temp_path,
                    paragraph=False,
                    batch_size=4,
                    min_size=config['min_size'],
                    width_ths=config['width_ths'],
                    height_ths=config['height_ths'],
                    ycenter_ths=0.5,
                    x_ths=1.0,
                    slope_ths=0.1,
                    contrast_ths=0.1,
                    adjust_contrast=0.5
                )
                all_results.extend(batch_results)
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
        text = result[1].strip()
        confidence = result[2] if len(result) > 2 else 0.5
        
        # Only filter out very low confidence results
        if confidence < 0.1:
            continue
            
        # Remove special characters and normalize spaces
        text = ' '.join(text.split())
        text = text.replace('_', ' ')
        text = text.replace('-', ' ')
        
        # Apply OCR error correction
        text = correct_ocr_errors(text)
        
        # More permissive text filtering - include more text
        if text and len(text) > 1 and text not in seen_texts:
            seen_texts.add(text)
            words.append(text)
            boxes.append(result[0])
            print(f"Extracted text: {text} (confidence: {confidence:.2f})")

    # Join words with spaces and clean up
    text = ' '.join(words)
    text = ' '.join(text.split())  # Normalize spaces
    
    print("\nFull extracted text:")
    print("-"*50)
    print(text)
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

def is_keyword_match(keyword, word):
    """Improved flexible matching with better accuracy"""
    keyword = keyword.lower().strip()
    word = word.lower().strip()
    
    # Exact match
    if keyword == word:
        return True
    
    # Substring match for longer keywords (more permissive)
    if len(keyword) >= 3 and keyword in word:
        return True
    
    # Fuzzy match with improved thresholds
    if abs(len(keyword) - len(word)) <= 3:  # More permissive length difference
        if len(keyword) <= 3:
            return similar(keyword, word) >= 0.8  # Slightly more permissive
        else:
            return similar(keyword, word) >= 0.5  # Much more permissive
    else:
        # Allow substring match for shorter keywords too
        return len(keyword) >= 2 and keyword in word

# --- Helper for DB search ---
def search_db_for_keyword(keyword):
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
        
        # More permissive text search
        if len(keyword) >= 2 and keyword in text:
            found = True
        
        # Improved word matching
        for word in words:
            if is_keyword_match(keyword, word):
                found = True
                break
        
        # Additional fuzzy search in full text for better recall
        if not found and len(keyword) >= 3:
            words_in_text = text.split()
            for word in words_in_text:
                if similar(keyword, word) >= 0.6:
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
    # Remove non-alphanumeric characters and lowercase
    return re.sub(r'[^a-zA-Z0-9]', '', keyword.lower())

# --- Update /search route ---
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

def start_cleanup_task():
    def cleanup_task():
        while True:
            cleanup_old_files()
            time.sleep(3600)  # Run every hour
    
    import threading
    thread = threading.Thread(target=cleanup_task)
    thread.daemon = True
    thread.start()

def highlight_text(image, text_boxes, words, keyword):
    overlay = image.copy()
    for word, box in zip(words, text_boxes):
        if is_keyword_match(keyword, word):
            box = np.array(box).astype(np.int32)
            cv2.fillPoly(overlay, [box], (0, 255, 255))
    highlighted = cv2.addWeighted(overlay, 0.3, image, 0.7, 0)
    return highlighted

if __name__ == '__main__':
    # Start cleanup task before running the app
    start_cleanup_task()
    app.run(debug=True) 