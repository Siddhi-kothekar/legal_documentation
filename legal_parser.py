import re
import json
from typing import Dict, List, Tuple, Optional

class LegalDocumentParser:
    """
    Parser for legal documents to extract case information, articles, laws, and sections
    """
    
    def __init__(self):
        # Common legal patterns and keywords
        self.case_patterns = {
            'case_number': [
                r'Case\s*No[.:]\s*([A-Z0-9\-/]+)',
                r'Case\s*Number[.:]\s*([A-Z0-9\-/]+)',
                r'File\s*No[.:]\s*([A-Z0-9\-/]+)',
                r'Docket\s*No[.:]\s*([A-Z0-9\-/]+)',
                r'([A-Z]{2,4}\s*\d{4,6})',  # State codes with numbers
            ],
            'court_name': [
                r'(Supreme\s*Court)',
                r'(High\s*Court)',
                r'(District\s*Court)',
                r'(Sessions\s*Court)',
                r'(Magistrate\s*Court)',
                r'(Family\s*Court)',
                r'(Consumer\s*Court)',
                r'(Labour\s*Court)',
            ],
            'judge_name': [
                r'Hon\'?ble\s+([A-Z][a-z]+\s+[A-Z][a-z]+)',
                r'Justice\s+([A-Z][a-z]+\s+[A-Z][a-z]+)',
                r'Judge\s+([A-Z][a-z]+\s+[A-Z][a-z]+)',
            ]
        }
        
        self.legal_sections = {
            'indian_penal_code': [
                r'Section\s+(\d+[A-Z]?)\s+of\s+IPC',
                r'IPC\s+Section\s+(\d+[A-Z]?)',
                r'under\s+Section\s+(\d+[A-Z]?)\s+IPC',
            ],
            'criminal_procedure_code': [
                r'Section\s+(\d+[A-Z]?)\s+of\s+CrPC',
                r'CrPC\s+Section\s+(\d+[A-Z]?)',
                r'under\s+Section\s+(\d+[A-Z]?)\s+CrPC',
            ],
            'civil_procedure_code': [
                r'Section\s+(\d+[A-Z]?)\s+of\s+CPC',
                r'CPC\s+Section\s+(\d+[A-Z]?)',
                r'under\s+Section\s+(\d+[A-Z]?)\s+CPC',
            ],
            'constitution': [
                r'Article\s+(\d+[A-Z]?)\s+of\s+Constitution',
                r'Constitution\s+Article\s+(\d+[A-Z]?)',
                r'under\s+Article\s+(\d+[A-Z]?)\s+Constitution',
            ],
            'evidence_act': [
                r'Section\s+(\d+[A-Z]?)\s+of\s+Evidence\s+Act',
                r'Evidence\s+Act\s+Section\s+(\d+[A-Z]?)',
            ],
            'contract_act': [
                r'Section\s+(\d+[A-Z]?)\s+of\s+Contract\s+Act',
                r'Contract\s+Act\s+Section\s+(\d+[A-Z]?)',
            ]
        }
        
        self.case_types = [
            'criminal', 'civil', 'family', 'consumer', 'labour', 'constitutional',
            'commercial', 'tax', 'property', 'divorce', 'custody', 'maintenance',
            'domestic violence', 'sexual harassment', 'fraud', 'theft', 'murder',
            'assault', 'defamation', 'breach of contract', 'negligence'
        ]
        
        self.legal_acts = [
            'Indian Penal Code', 'Criminal Procedure Code', 'Civil Procedure Code',
            'Indian Evidence Act', 'Indian Contract Act', 'Hindu Marriage Act',
            'Muslim Personal Law', 'Consumer Protection Act', 'Labour Law',
            'Constitution of India', 'Right to Information Act', 'Prevention of Corruption Act',
            'Narcotic Drugs and Psychotropic Substances Act', 'Arms Act',
            'Motor Vehicles Act', 'Income Tax Act', 'Companies Act'
        ]
        
        # Incident report aspects and keywords - PRIORITIZED by specificity
        self.incident_aspects = {
            # High priority - specific terms first
            'fire': ['fire accident', 'fire broke out', 'fire brigade', 'fire incident', 'gas cylinder explosion', 'burning', 'blaze', 'flame', 'fire damage', 'smoke', 'arson', 'fire'],
            'vehicle_accident': ['bus accident', 'car accident', 'vehicle accident', 'truck accident', 'road accident', 'traffic accident', 'collision', 'crash on road'],
            'fatal': ['fatal accident', 'killed', 'death', 'deceased', 'died', 'fatality', 'fatal', 'mortality'],
            'property': ['property damage', 'damaged', 'destroyed', 'destruction', 'loss of property', 'property'],
            'medical': ['burn injuries', 'injured', 'severe burn', 'medical', 'hospital', 'treatment', 'ambulance'],
            'investigation': ['investigation', 'investigating', 'investigate', 'inquiry', 'examination', 'analysis'],
            'incident': ['incident', 'occurrence', 'event', 'happening', 'situation'],
            'agreement': ['agreement', 'contract', 'signature', 'signed', 'party', 'parties', 'terms'],
            'legal': ['legal', 'law', 'legal document', 'legal matter', 'legal issue'],
            'disclosure': ['disclosure', 'disclose', 'confidential', 'non-disclosure', 'nda', 'non disclosure']
        }
        
        # Legal provisions, articles, and sections for different report types
        self.report_legal_provisions = {
            'fire': {
                'acts': ['Fire Services Act', 'Building Safety Act', 'Insurance Act'],
                'sections': ['Section 3 - Duty to Report Fire Incidents', 'Section 8 - Fire Safety Requirements', 
                           'Section 304 IPC - Negligence (applicable if negligence caused fire)'],
                'articles': ['Article 21 - Right to Life and Safety'],
                'codes': ['Fire Safety Code', 'Building Safety Code']
            },
            'vehicle_accident': {
                'acts': ['Motor Vehicles Act', 'Road Safety Act'],
                'sections': ['Section 177 MV Act - General provision for punishment of offences', 
                           'Section 184 MV Act - Dangerous driving', 
                           'Section 279 IPC - Rash driving or riding on a public way',
                           'Section 304A IPC - Causing death by negligence'],
                'articles': ['Article 21 - Right to Life'],
                'codes': ['Traffic Code', 'Vehicle Registration Code']
            },
            'fatal': {
                'acts': ['Indian Penal Code', 'CrPC', 'Motor Vehicles Act'],
                'sections': ['Section 302 IPC - Punishment for murder',
                           'Section 304 IPC - Culpable homicide not amounting to murder',
                           'Section 304A IPC - Causing death by negligence',
                           'Section 174 CrPC - Police to enquire and report on death'],
                'articles': ['Article 21 - Right to Life', 'Article 14 - Right to Equality'],
                'codes': ['CrPC Section 176 - Inquiry by Magistrate', 'FIR under Section 154 CrPC']
            },
            'investigation': {
                'acts': ['Criminal Procedure Code', 'Evidence Act'],
                'sections': ['Section 154 CrPC - FIR registration',
                           'Section 156 CrPC - Power to investigate',
                           'Section 157 CrPC - Procedure for investigation',
                           'Section 161 CrPC - Examination of witnesses',
                           'Section 164 CrPC - Recording of confessions'],
                'articles': ['Article 20 - Protection against self-incrimination'],
                'codes': ['CrPC', 'Evidence Code']
            },
            'property': {
                'acts': ['Indian Penal Code', 'Property Act', 'Insurance Act'],
                'sections': ['Section 425 IPC - Mischief',
                           'Section 427 IPC - Mischief causing damage',
                           'Section 447 IPC - Criminal trespass'],
                'articles': ['Article 300A - Right to Property'],
                'codes': ['Insurance Code']
            },
            'agreement': {
                'acts': ['Contract Act', 'Indian Contract Act'],
                'sections': ['Section 10 - Essential elements of valid contract',
                           'Section 2(h) - Definition of contract',
                           'Section 13 - Consent defined'],
                'articles': ['Commercial Law Provisions'],
                'codes': ['Contract Code']
            },
            'disclosure': {
                'acts': ['Contract Act', 'Information Security Act'],
                'sections': ['Section 2(g) - Void agreements',
                           'Section 13 - Valid consent required'],
                'articles': ['Privacy Provisions', 'Commercial Confidentiality'],
                'codes': ['Data Protection Code', 'Confidentiality Code']
            },
            'medical': {
                'acts': ['Medical Council Act', 'Motor Vehicles Act'],
                'sections': ['Section 304 IPC - Causing death by negligence',
                           'Section 338 IPC - Causing grievous hurt by act endangering life',
                           'Section 166A MV Act - Medical negligence'],
                'articles': ['Article 21 - Right to Health and Life'],
                'codes': ['Medical Ethics Code']
            }
        }

    def extract_case_information(self, text: str) -> Dict:
        """Extract case-related information from legal document text"""
        case_info = {
            'case_number': None,
            'court_name': None,
            'judge_name': None,
            'case_type': None,
            'parties': [],
            'date': None,
            'status': None
        }
        
        # Extract case number
        for pattern in self.case_patterns['case_number']:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                case_info['case_number'] = match.group(1).strip()
                break
        
        # Extract court name
        for pattern in self.case_patterns['court_name']:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                case_info['court_name'] = match.group(1).strip()
                break
        
        # Extract judge name
        for pattern in self.case_patterns['judge_name']:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                case_info['judge_name'] = match.group(1).strip()
                break
        
        # Extract case type
        text_lower = text.lower()
        for case_type in self.case_types:
            if case_type in text_lower:
                case_info['case_type'] = case_type.title()
                break
        
        # Extract parties (plaintiff vs defendant)
        parties_pattern = r'(plaintiff|petitioner|appellant|complainant)[\s\S]*?vs?\.?\s*([A-Za-z\s]+)'
        match = re.search(parties_pattern, text, re.IGNORECASE)
        if match:
            case_info['parties'] = [match.group(1).strip(), match.group(2).strip()]
        
        # Extract date
        date_patterns = [
            r'(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})',
            r'(\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{2,4})',
        ]
        for pattern in date_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                case_info['date'] = match.group(1).strip()
                break
        
        return case_info

    def extract_legal_sections(self, text: str) -> Dict:
        """Extract legal sections, articles, and acts mentioned in the document"""
        legal_sections = {
            'indian_penal_code': [],
            'criminal_procedure_code': [],
            'civil_procedure_code': [],
            'constitution': [],
            'evidence_act': [],
            'contract_act': [],
            'other_acts': []
        }
        
        # Extract sections from different acts
        for act_name, patterns in self.legal_sections.items():
            for pattern in patterns:
                matches = re.findall(pattern, text, re.IGNORECASE)
                if matches:
                    legal_sections[act_name].extend(matches)
        
        # Remove duplicates
        for act in legal_sections:
            legal_sections[act] = list(set(legal_sections[act]))
        
        # Extract other acts mentioned
        for act in self.legal_acts:
            if act.lower() in text.lower():
                legal_sections['other_acts'].append(act)
        
        return legal_sections

    def extract_legal_analysis(self, text: str) -> Dict:
        """Comprehensive legal document analysis"""
        analysis = {
            'case_information': self.extract_case_information(text),
            'legal_sections': self.extract_legal_sections(text),
            'key_legal_terms': self.extract_key_legal_terms(text),
            'document_type': self.identify_document_type(text),
            'legal_issues': self.extract_legal_issues(text),
            'precedents': self.extract_precedents(text),
            'judgment_summary': self.extract_judgment_summary(text)
        }
        
        return analysis

    def extract_key_legal_terms(self, text: str) -> List[str]:
        """Extract key legal terms and concepts"""
        legal_terms = [
            'bail', 'warrant', 'summons', 'affidavit', 'injunction', 'stay',
            'interim order', 'final order', 'appeal', 'revision', 'writ',
            'habeas corpus', 'mandamus', 'prohibition', 'certiorari', 'quashing',
            'conviction', 'acquittal', 'sentence', 'fine', 'imprisonment',
            'compensation', 'damages', 'injunction', 'specific performance',
            'breach of contract', 'negligence', 'tort', 'liability', 'duty of care'
        ]
        
        found_terms = []
        text_lower = text.lower()
        for term in legal_terms:
            if term in text_lower:
                found_terms.append(term.title())
        
        return list(set(found_terms))

    def identify_document_type(self, text: str) -> str:
        """Identify the type of legal document"""
        text_lower = text.lower()
        
        if any(word in text_lower for word in ['judgment', 'order', 'decree']):
            return 'Judgment/Order'
        elif any(word in text_lower for word in ['petition', 'application', 'plaint']):
            return 'Petition/Application'
        elif any(word in text_lower for word in ['fir', 'first information report']):
            return 'FIR'
        elif any(word in text_lower for word in ['charge sheet', 'chargesheet']):
            return 'Charge Sheet'
        elif any(word in text_lower for word in ['contract', 'agreement']):
            return 'Contract/Agreement'
        elif any(word in text_lower for word in ['will', 'testament']):
            return 'Will/Testament'
        else:
            return 'Legal Document'

    def extract_legal_issues(self, text: str) -> List[str]:
        """Extract legal issues and questions of law"""
        issues = []
        
        # Look for "issue" patterns
        issue_patterns = [
            r'Issue\s+No[.:]\s*\d+[.:]\s*([^?]+)\?',
            r'Question\s+of\s+law[.:]\s*([^?]+)\?',
            r'Whether\s+([^?]+)\?',
        ]
        
        for pattern in issue_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE | re.DOTALL)
            issues.extend([match.strip() for match in matches])
        
        return issues

    def extract_precedents(self, text: str) -> List[str]:
        """Extract case law precedents mentioned"""
        precedents = []
        
        # Look for case citations
        citation_patterns = [
            r'([A-Z][a-z]+\s+v\.?\s+[A-Z][a-z]+)',
            r'([A-Z][a-z]+\s+vs\.?\s+[A-Z][a-z]+)',
            r'([A-Z][a-z]+\s+and\s+[A-Z][a-z]+\s+v\.?\s+[A-Z][a-z]+)',
        ]
        
        for pattern in citation_patterns:
            matches = re.findall(pattern, text)
            precedents.extend(matches)
        
        return list(set(precedents))

    def extract_judgment_summary(self, text: str) -> str:
        """Extract a brief summary of the judgment or decision"""
        # Look for common judgment conclusion patterns
        conclusion_patterns = [
            r'In\s+view\s+of\s+the\s+above[^.]*\.',
            r'For\s+the\s+reasons\s+stated\s+above[^.]*\.',
            r'Accordingly[^.]*\.',
            r'Therefore[^.]*\.',
        ]
        
        for pattern in conclusion_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
            if match:
                return match.group(0).strip()
        
        # If no specific conclusion found, return first few sentences
        sentences = text.split('.')[:3]
        return '. '.join(sentences).strip() + '.'

    def get_section_description(self, act: str, section: str) -> str:
        """Get description of a legal section (placeholder for future enhancement)"""
        descriptions = {
            'indian_penal_code': {
                '302': 'Murder',
                '304': 'Culpable homicide not amounting to murder',
                '420': 'Cheating and dishonestly inducing delivery of property',
                '376': 'Punishment for rape',
                '498A': 'Husband or relative of husband of a woman subjecting her to cruelty'
            },
            'criminal_procedure_code': {
                '154': 'Information in cognizable cases',
                '161': 'Examination of witnesses by police',
                '164': 'Recording of confessions and statements',
                '438': 'Direction for grant of bail to person apprehending arrest'
            }
        }
        
        if act in descriptions and section in descriptions[act]:
            return descriptions[act][section]
        
        return f"Section {section} of {act.replace('_', ' ').title()}"
    
    def extract_incident_aspects(self, text: str) -> List[str]:
        """Extract incident report aspects and categorize the document with improved accuracy"""
        text_lower = text.lower()
        detected_aspects = []
        aspect_scores = {}
        
        # Scoring system for better accuracy
        for aspect, keywords in self.incident_aspects.items():
            score = 0
            for keyword in keywords:
                count = text_lower.count(keyword)
                score += count
            
            # Include aspect if score > 0 and meets confidence threshold
            if score > 0:
                aspect_scores[aspect] = score
        
        # Sort by score and return aspects
        detected_aspects = sorted(aspect_scores, key=aspect_scores.get, reverse=True)
        
        return detected_aspects
    
    def identify_report_type(self, text: str) -> str:
        """Identify the type of report based on content"""
        text_lower = text.lower()
        
        # Check for specific report types
        if any(word in text_lower for word in ['fire incident', 'fire report', 'fire damage']):
            return 'Fire Incident Report'
        elif any(word in text_lower for word in ['investigation report', 'investigation', 'inquiry']):
            return 'Investigation Report'
        elif any(word in text_lower for word in ['accident report', 'vehicle accident', 'traffic accident']):
            return 'Accident Report'
        elif any(word in text_lower for word in ['fatal', 'fatality', 'death report']):
            return 'Fatal Incident Report'
        elif any(word in text_lower for word in ['property damage', 'damage report']):
            return 'Property Damage Report'
        elif any(word in text_lower for word in ['non-disclosure', 'nda', 'confidential']):
            return 'Non-Disclosure Agreement'
        elif any(word in text_lower for word in ['agreement', 'contract']):
            return 'Agreement Document'
        elif any(word in text_lower for word in ['legal', 'case', 'court']):
            return 'Legal Document'
        else:
            return 'General Report'
    
    def extract_applicable_provisions(self, text: str, detected_aspects: List[str]) -> Dict:
        """Extract applicable legal provisions based on detected aspects"""
        provisions = {
            'acts': [],
            'sections': [],
            'articles': [],
            'codes': []
        }
        
        # Check document text for mentioned acts, sections, articles
        text_lower = text.lower()
        
        # Extract sections from text
        section_patterns = [
            r'Section\s+(\d+[A-Z]?)\s+of\s+([A-Za-z\s]+)',
            r'Section\s+(\d+[A-Z]?)\s+(IPC|CrPC|CPC|MV\s+Act)',
            r'([A-Za-z\s]+)\s+Section\s+(\d+[A-Z]?)'
        ]
        
        for pattern in section_patterns:
            matches = re.findall(pattern, text)
            for match in matches:
                if len(match) == 2:
                    provisions['sections'].append(f"Section {match[0]} of {match[1]}")
                elif len(match) >= 2:
                    provisions['sections'].append(f"Section {match[-1]}")
        
        # Extract articles
        article_patterns = [
            r'Article\s+(\d+[A-Z]?)\s+of\s+([A-Za-z\s]+)',
            r'Article\s+(\d+[A-Z]?)'
        ]
        
        for pattern in article_patterns:
            matches = re.findall(pattern, text)
            for match in matches:
                provisions['articles'].append(f"Article {match if isinstance(match, str) else match[0]}")
        
        # Get provisions based on detected aspects
        for aspect in detected_aspects:
            if aspect in self.report_legal_provisions:
                aspect_provisions = self.report_legal_provisions[aspect]
                provisions['acts'].extend(aspect_provisions['acts'])
                provisions['sections'].extend(aspect_provisions['sections'])
                provisions['articles'].extend(aspect_provisions['articles'])
                provisions['codes'].extend(aspect_provisions['codes'])
        
        # Remove duplicates
        for key in provisions:
            provisions[key] = list(set(provisions[key]))
        
        return provisions
    
    def get_document_summary(self, text: str) -> Dict:
        """Get comprehensive document summary with aspects"""
        incident_aspects = self.extract_incident_aspects(text)
        
        summary = {
            'document_type': self.identify_document_type(text),
            'report_type': self.identify_report_type(text),
            'incident_aspects': incident_aspects,
            'legal_terms': self.extract_key_legal_terms(text),
            'applicable_provisions': self.extract_applicable_provisions(text, incident_aspects),
            'content_summary': self.extract_judgment_summary(text)
        }
        
        return summary

    def format_legal_analysis(self, analysis: Dict) -> str:
        """Format legal analysis into a readable summary"""
        summary = []
        
        # Case Information
        case_info = analysis['case_information']
        if case_info['case_number']:
            summary.append(f"📋 Case Number: {case_info['case_number']}")
        if case_info['court_name']:
            summary.append(f"⚖️ **Court:** {case_info['court_name']}")
        if case_info['judge_name']:
            summary.append(f"👨‍⚖️ **Judge:** {case_info['judge_name']}")
        if case_info['case_type']:
            summary.append(f"📝 **Case Type:** {case_info['case_type']}")
        
        # Legal Sections
        legal_sections = analysis['legal_sections']
        for act, sections in legal_sections.items():
            if sections:
                act_name = act.replace('_', ' ').title()
                summary.append(f"📚 **{act_name}:** {', '.join(sections)}")
        
        # Document Type
        summary.append(f"📄 Document Type: {analysis['document_type']}")
        
        # Key Legal Terms
        if analysis['key_legal_terms']:
            summary.append(f"🔑 Key Terms: {', '.join(analysis['key_legal_terms'][:5])}")
        
        # Legal Issues
        if analysis['legal_issues']:
            summary.append(f"❓ Legal Issues: {len(analysis['legal_issues'])} issues identified")
        
        return '\n'.join(summary)

