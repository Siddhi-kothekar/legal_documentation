import sys
import os
import json
from PyQt5.QtWidgets import (QApplication, QMainWindow, QPushButton, QLabel, 
                           QVBoxLayout, QHBoxLayout, QWidget, QLineEdit, 
                           QFileDialog, QScrollArea, QGridLayout, QDesktopWidget)
from PyQt5.QtGui import QPixmap, QImage, QColor, QPainter
from PyQt5.QtCore import Qt, QPropertyAnimation, QEasingCurve, pyqtProperty
import easyocr
import cv2
import numpy as np
import torch
from difflib import SequenceMatcher  # Fuzzy match utility


class GlowButton(QPushButton):
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self._glow_radius = 0
        self._glow_color = QColor(0, 150, 255, 0)
        
        # Create animation
        self.animation = QPropertyAnimation(self, b"glow_radius")
        self.animation.setDuration(1500)  # 1.5 seconds
        self.animation.setStartValue(0)
        self.animation.setEndValue(10)
        self.animation.setEasingCurve(QEasingCurve.InOutQuad)
        self.animation.setLoopCount(-1)  # Infinite loop
        
        # Create color animation
        self.color_animation = QPropertyAnimation(self, b"glow_color")
        self.color_animation.setDuration(1500)
        self.color_animation.setStartValue(QColor(0, 150, 255, 0))
        self.color_animation.setEndValue(QColor(0, 150, 255, 150))
        self.color_animation.setEasingCurve(QEasingCurve.InOutQuad)
        self.color_animation.setLoopCount(-1)
        
        # Start animations
        self.animation.start()
        self.color_animation.start()
        
    @pyqtProperty(int)
    def glow_radius(self):
        return self._glow_radius
        
    @glow_radius.setter
    def glow_radius(self, radius):
        self._glow_radius = radius
        self.update()
        
    @pyqtProperty(QColor)
    def glow_color(self):
        return self._glow_color
        
    @glow_color.setter
    def glow_color(self, color):
        self._glow_color = color
        self.update()
        
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        # Draw glow effect
        glow_rect = self.rect().adjusted(-self._glow_radius, -self._glow_radius,
                                       self._glow_radius, self._glow_radius)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self._glow_color)
        painter.drawRoundedRect(glow_rect, 5, 5)


class ImageSearchApp(QMainWindow):
    def __init__(self):
        super().__init__()
        print("Initializing ImageSearchApp...")
        self.setWindowTitle("Upload Photo")
        self.setGeometry(100, 100, 1200, 800)
        self.center_on_screen()
        self.setWindowState(Qt.WindowActive)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

        # Load model config
        print("Loading EasyOCR model...")
        try:
            with open('model_config.json', 'r') as f:
                model_config = json.load(f)
                print(f"Using trained model with {model_config['training_data']} training samples")
        except FileNotFoundError:
            print("No trained model found, using default configuration")
            model_config = {'model_type': 'english_g2'}

        # Load EasyOCR
        self.reader = easyocr.Reader(['en'], 
                                     model_storage_directory='./models',
                                     download_enabled=True,
                                     gpu=True if torch.cuda.is_available() else False)
        print("EasyOCR model loaded successfully")

        self.images = {}  # {image_path: {'text': text, 'boxes': boxes, 'words': words}}

        self.init_ui()

    def deskew_image(self, image):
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

    def remove_lines(self, image):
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

    def detect_text_regions(self, image):
        """Detect regions containing text"""
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
        
        # Find contours
        cnts = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cnts = cnts[0] if len(cnts) == 2 else cnts[1]
        
        # Filter contours by size and aspect ratio
        text_regions = []
        for c in cnts:
            x, y, w, h = cv2.boundingRect(c)
            aspect_ratio = w / float(h)
            if 0.1 < aspect_ratio < 10 and w > 20 and h > 20:
                text_regions.append((x, y, w, h))
        
        return text_regions

    def preprocess_image(self, image):
        # Convert to grayscale
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        
        # Deskew the image
        deskewed = self.deskew_image(image)
        
        # Remove lines
        no_lines = self.remove_lines(deskewed)
        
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

    def correct_ocr_errors(self, text):
        """Correct common OCR errors using dictionary and context"""
        # Dictionary of common OCR mistakes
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
        
        # Apply corrections
        for wrong, right in corrections.items():
            text = text.replace(wrong, right)
        
        return text

    def similar(self, a, b):
        """Improved fuzzy matching with multiple similarity measures"""
        # Convert to lowercase and strip
        a = a.lower().strip()
        b = b.lower().strip()
        
        # Basic checks
        if not a or not b:
            return 0.0
        if a == b:
            return 1.0
            
        # Levenshtein distance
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
        
        # Calculate multiple similarity measures
        distance = levenshtein_distance(a, b)
        max_length = max(len(a), len(b))
        similarity = 1.0 - (distance / max_length)
        
        # Check for partial matches
        if len(a) > len(b):
            longer, shorter = a, b
        else:
            longer, shorter = b, a
            
        if shorter in longer:
            similarity = max(similarity, 0.8)
            
        # Check for common OCR mistakes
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
                fixed_similarity = self.similar(a_fixed, b_fixed)
                similarity = max(similarity, fixed_similarity)
                
        # Check for phonetic similarity
        def get_phonetic(word):
            # Simple phonetic representation
            word = word.lower()
            word = word.replace('ph', 'f')
            word = word.replace('gh', '')
            word = word.replace('ck', 'k')
            word = word.replace('qu', 'kw')
            return word
            
        phonetic_a = get_phonetic(a)
        phonetic_b = get_phonetic(b)
        if phonetic_a == phonetic_b:
            similarity = max(similarity, 0.7)
            
        return similarity

    def center_on_screen(self):
        screen = QDesktopWidget().screenGeometry()
        x = (screen.width() - self.width()) // 2
        y = (screen.height() - self.height()) // 2
        self.move(x, y)

    def init_ui(self):
        print("Setting up UI components...")
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        
        # Set dark blue theme
        self.setStyleSheet("""
            QMainWindow {
                background-color: #1a1a2e;
            }
            QWidget {
                background-color: #1a1a2e;
                color: #ffffff;
            }
            QPushButton {
                background-color: #16213e;
                color: white;
                border: 3px solid #00ff00;
                border-radius: 5px;
                padding: 12px;
                font-weight: bold;
                font-size: 16px;
                min-height: 40px;
            }
            QPushButton:hover {
                background-color: #0f3460;
                border: 3px solid #00ff00;
                border-style: solid;
                border-width: 3px;
            }
            QLineEdit {
                background-color: #16213e;
                color: white;
                border: 2px solid #0f3460;
                border-radius: 5px;
                padding: 12px;
                font-size: 16px;
                min-height: 40px;
            }
            QLabel {
                color: white;
                font-size: 14px;
            }
            QScrollArea {
                border: none;
            }
        """)

        # Create a header widget with gradient background
        header = QWidget()
        header.setStyleSheet("""
            QWidget {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                          stop:0 #16213e, stop:1 #0f3460);
                border-radius: 10px;
            }
        """)
        header_layout = QVBoxLayout(header)
        
        # Upload button with icon
        upload_btn = QPushButton("📁 Upload Photo")
        upload_btn.setStyleSheet("""
            QPushButton {
                background-color: #0f3460;
                color: white;
                border: 3px solid #00ff00;
                border-radius: 5px;
                padding: 12px;
                font-weight: bold;
                font-size: 16px;
                min-height: 40px;
            }
            QPushButton:hover {
                background-color: #16213e;
                border: 3px solid #00ff00;
                border-style: solid;
                border-width: 3px;
            }
        """)
        upload_btn.clicked.connect(self.upload_images)
        header_layout.addWidget(upload_btn)
        
        # Search section
        search_container = QWidget()
        search_container.setStyleSheet("""
            QWidget {
                background-color: #16213e;
                border-radius: 10px;
                padding: 10px;
            }
        """)
        search_layout = QHBoxLayout(search_container)
        
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Enter search keyword...")
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #0f3460;
                color: white;
                border: 2px solid #16213e;
                border-radius: 5px;
                padding: 12px;
                font-size: 16px;
                min-height: 40px;
            }
        """)
        
        search_btn = QPushButton("🔎 Search")
        search_btn.setStyleSheet("""
            QPushButton {
                background-color: #0f3460;
                color: white;
                border: 3px solid #00ff00;
                border-radius: 5px;
                padding: 12px;
                font-weight: bold;
                font-size: 16px;
                min-height: 40px;
            }
            QPushButton:hover {
                background-color: #16213e;
                border: 3px solid #00ff00;
                border-style: solid;
                border-width: 3px;
            }
        """)
        search_btn.clicked.connect(self.search_images)
        
        search_layout.addWidget(self.search_input)
        search_layout.addWidget(search_btn)
        header_layout.addWidget(search_container)
        
        layout.addWidget(header)

        # Results area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                border: none;
                background-color: #1a1a2e;
            }
            QScrollBar:vertical {
                border: none;
                background: #16213e;
                width: 10px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #0f3460;
                min-height: 20px;
                border-radius: 5px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)
        
        self.results_widget = QWidget()
        self.results_layout = QGridLayout(self.results_widget)
        self.results_layout.setSpacing(20)
        self.results_layout.setContentsMargins(20, 20, 20, 20)
        scroll.setWidget(self.results_widget)
        layout.addWidget(scroll)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("""
            QLabel {
                color: #e94560;
                font-size: 14px;
                padding: 10px;
            }
        """)
        layout.addWidget(self.status_label)
        print("UI setup completed")

    def highlight_text(self, image, text_boxes, words, keyword):
        overlay = image.copy()
        keyword = keyword.lower()

        for word, box in zip(words, text_boxes):
            # Lower the similarity threshold to catch more matches
            if self.similar(keyword, word.lower()) >= 0.5:  # Reduced from 0.6 to 0.5
                box = np.array(box).astype(np.int32)
                cv2.fillPoly(overlay, [box], (255, 255, 0))

        highlighted = cv2.addWeighted(overlay, 0.3, image, 0.7, 0)
        return highlighted

    def upload_images(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Images",
            "",
            "Image Files (*.png *.jpg *.jpeg)"
        )

        if files:
            self.status_label.setText("Processing images...")
            QApplication.processEvents()

            for file_path in files:
                print(f"Processing image: {file_path}")
                image = cv2.imread(file_path)
                if image is None:
                    print(f"Error reading image: {file_path}")
                    continue

                # Resize image if needed
                height, width = image.shape[:2]
                if width > 2000 or height > 2000:
                    scale = min(2000/width, 2000/height)
                    image = cv2.resize(image, None, fx=scale, fy=scale)
                elif width < 300 or height < 300:
                    scale = max(300/width, 300/height)
                    image = cv2.resize(image, None, fx=scale, fy=scale)

                # Try multiple preprocessing methods
                processed_images = []
                processed_images.append(self.preprocess_image(image))
                
                # Try with different contrast adjustments
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
                enhanced = clahe.apply(gray)
                processed_images.append(cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR))

                # Combine results from all processed images
                all_results = []
                for processed_image in processed_images:
                    temp_path = f"temp_processed_{os.path.basename(file_path)}"
                    cv2.imwrite(temp_path, processed_image)

                    # Enhanced OCR configuration with multiple attempts - using model config values
                    for config in [
                        {'min_size': 10, 'width_ths': 0.7, 'height_ths': 0.7},  # From model_config.json
                        {'min_size': 5, 'width_ths': 0.8, 'height_ths': 0.8},   # More permissive
                        {'min_size': 3, 'width_ths': 0.9, 'height_ths': 0.9},   # Very permissive
                        {'min_size': 15, 'width_ths': 0.6, 'height_ths': 0.6}   # Less permissive for large text
                    ]:
                        try:
                            batch_results = self.reader.readtext(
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
                    text = self.correct_ocr_errors(text)
                    
                    # More permissive text filtering - include more text
                    if text and len(text) > 1 and text not in seen_texts:
                        seen_texts.add(text)
                        words.append(text)
                        boxes.append(result[0])

                # Join words with spaces and clean up
                text = ' '.join(words)
                text = ' '.join(text.split())  # Normalize spaces

                self.images[file_path] = {
                    'text': text.lower(),
                    'boxes': boxes,
                    'words': words
                }
                print(f"Extracted text: {text}")

            self.status_label.setText(f"Uploaded {len(files)} images")

    def search_images(self):
        # Clear previous results
        for i in reversed(range(self.results_layout.count())): 
            self.results_layout.itemAt(i).widget().setParent(None)

        keyword = self.search_input.text().strip().lower()
        if not keyword:
            self.status_label.setText("Please enter a search keyword")
            return

        print(f"Searching for keyword: {keyword}")
        matching_images = []
        
        # Search through all images
        for image_path, data in self.images.items():
            # Check if keyword exists in the full text
            if keyword in data['text']:
                matching_images.append(image_path)
                continue
                
            # Check individual words with improved fuzzy matching
            for word in data['words']:
                if self.similar(keyword, word.lower()) >= 0.5:
                    matching_images.append(image_path)
                    break
            
            # Additional fuzzy search in full text for better recall
            if not matching_images or image_path not in matching_images:
                words_in_text = data['text'].split()
                for word in words_in_text:
                    if self.similar(keyword, word) >= 0.6:
                        matching_images.append(image_path)
                        break

        if not matching_images:
            self.status_label.setText("No matching images found")
            return

        # Display matching images
        for idx, image_path in enumerate(matching_images):
            row = idx // 2
            col = idx % 2

            container = QWidget()
            container.setStyleSheet("""
                QWidget {
                    background-color: #16213e;
                    border-radius: 10px;
                    padding: 10px;
                }
            """)
            container_layout = QVBoxLayout(container)
            container_layout.setSpacing(10)

            # Read and process image
            image = cv2.imread(image_path)
            if image is None:
                print(f"Error reading image: {image_path}")
                continue

            # Convert to RGB for display
            image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            
            # Highlight matching text
            highlighted = self.highlight_text(
                image, 
                self.images[image_path]['boxes'],
                self.images[image_path]['words'],
                keyword
            )

            # Create and display image
            height, width = highlighted.shape[:2]
            bytes_per_line = 3 * width
            qt_image = QImage(highlighted.data, width, height, bytes_per_line, QImage.Format_RGB888)
            pixmap = QPixmap.fromImage(qt_image)
            scaled_pixmap = pixmap.scaled(800, 800, Qt.KeepAspectRatio)  # Increased size

            image_label = QLabel()
            image_label.setPixmap(scaled_pixmap)
            image_label.setAlignment(Qt.AlignCenter)
            container_layout.addWidget(image_label)

            # Display filename
            name_label = QLabel(os.path.basename(image_path))
            name_label.setStyleSheet("""
                QLabel {
                    color: #e94560;
                    font-weight: bold;
                    font-size: 16px;
                }
            """)
            name_label.setAlignment(Qt.AlignCenter)
            container_layout.addWidget(name_label)

            # Display extracted text
            text_label = QLabel(self.images[image_path]['text'][:100] + "...")
            text_label.setStyleSheet("""
                QLabel {
                    color: white;
                    font-size: 14px;
                }
            """)
            text_label.setWordWrap(True)
            text_label.setAlignment(Qt.AlignCenter)
            container_layout.addWidget(text_label)

            self.results_layout.addWidget(container, row, col)

        self.status_label.setText(f"Found {len(matching_images)} matching images")


if __name__ == "__main__":
    print("Starting application...")
    app = QApplication(sys.argv)
    window = ImageSearchApp()
    print("Showing main window...")
    window.show()
    print("Entering main event loop...")
    sys.exit(app.exec_())