"""
AI-powered search utilities for fuzzy matching and natural language processing.
Handles spell correction, synonym matching, and intelligent query parsing.
"""

import re
from rapidfuzz import fuzz, process
from typing import Dict, List, Tuple, Optional

# Property-specific spell correction dictionary
PROPERTY_TERMS_DICT = {
    # Common misspellings
    'bedrom': 'bedroom',
    'bedrrom': 'bedroom',
    'bedoom': 'bedroom',
    'bedroms': 'bedrooms',
    'bathrom': 'bathroom',
    'bathrrom': 'bathroom',
    'bathoom': 'bathroom',
    'bathroms': 'bathrooms',
    'apartmnt': 'apartment',
    'appartment': 'apartment',
    'appartmnt': 'apartment',
    'apartmen': 'apartment',
    'hse': 'house',
    'hous': 'house',
    'ofice': 'office',
    'offce': 'office',
    'gated': 'gated',
    'gted': 'gated',
    'parkin': 'parking',
    'pakring': 'parking',
    'luxry': 'luxury',
    'luxuary': 'luxury',
    'swiming': 'swimming',
    'swimmin': 'swimming',
    'nairobi': 'nairobi',
    'nirobi': 'nairobi',
    'nairob': 'nairobi',
    'westland': 'westlands',
    'westlnds': 'westlands',
    'kilimani': 'kilimani',
    'kilimni': 'kilimani',
}

# Number words to digits
NUMBER_WORDS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4,
    'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9,
    'ten': 10, 'eleven': 11, 'twelve': 12, 'thirteen': 13,
    'fourteen': 14, 'fifteen': 15, 'sixteen': 16, 'seventeen': 17,
    'eighteen': 18, 'nineteen': 19, 'twenty': 20,
    # Misspellings
    'tow': 2, 'too': 2, 'tu': 2, 'tre': 3, 'for': 4, 'foor': 4,
    'fiv': 5, 'siks': 6, 'sikx': 6,
}

# Synonym dictionary for property types
PROPERTY_SYNONYMS = {
    'flat': 'apartment',
    'flats': 'apartments',
    'condo': 'apartment',
    'condos': 'apartments',
    'home': 'house',
    'homes': 'house',
    'villa': 'villas',
    'townhouse': 'townhomes',
    'townhouses': 'townhomes',
    'duplex': 'duplexes',
    'studio': 'apartments',
    'bedsitter': 'apartments',
    'bedsit': 'apartments',
    'single room': 'apartments',
    'shop': 'shop',
    'store': 'shop',
    'retail': 'shop',
    'office space': 'office',
    'workspace': 'office',
    'commercial': 'office',
}

# Location nicknames (Kenyan context)
LOCATION_SYNONYMS = {
    'cbd': 'central business district',
    'town': 'nairobi',
    'nai': 'nairobi',
    'nrb': 'nairobi',
    'westy': 'westlands',
    'kili': 'kilimani',
    'kile': 'kilimani',
    'karen': 'karen',
    'lavington': 'lavington',
    'kileleshwa': 'kileleshwa',
    'kilele': 'kileleshwa',
}

# Amenity keywords
AMENITY_KEYWORDS = {
    'pool': ['swimming pool', 'pool'],
    'gym': ['gym', 'fitness center', 'fitness'],
    'parking': ['parking', 'garage', 'carport'],
    'security': ['security', 'cctv', 'guard', 'watchman', 'gated'],
    'wifi': ['wifi', 'internet', 'fiber'],
    'water': ['water', 'borehole', 'municipal'],
    'garden': ['garden', 'yard', 'lawn'],
    'balcony': ['balcony', 'veranda', 'terrace'],
}


def correct_spelling(text: str) -> Tuple[str, List[str]]:
    """
    Correct common spelling mistakes in property search queries.
    Returns corrected text and list of corrections made.
    """
    corrections = []
    words = text.lower().split()
    corrected_words = []
    
    for word in words:
        # Remove punctuation for matching
        clean_word = re.sub(r'[^\w\s]', '', word)
        
        # Check exact match first
        if clean_word in PROPERTY_TERMS_DICT:
            corrected = PROPERTY_TERMS_DICT[clean_word]
            corrections.append(f"{clean_word} → {corrected}")
            corrected_words.append(corrected)
        else:
            # Fuzzy match for close misspellings
            match = process.extractOne(
                clean_word, 
                PROPERTY_TERMS_DICT.keys(), 
                scorer=fuzz.ratio,
                score_cutoff=85  # 85% similarity threshold
            )
            if match:
                corrected = PROPERTY_TERMS_DICT[match[0]]
                corrections.append(f"{clean_word} → {corrected}")
                corrected_words.append(corrected)
            else:
                corrected_words.append(word)
    
    return ' '.join(corrected_words), corrections


def convert_number_words(text: str) -> str:
    """Convert number words to digits (e.g., 'two bedroom' → '2 bedroom')"""
    words = text.lower().split()
    converted_words = []
    
    for word in words:
        clean_word = re.sub(r'[^\w\s]', '', word)
        if clean_word in NUMBER_WORDS:
            converted_words.append(str(NUMBER_WORDS[clean_word]))
        else:
            converted_words.append(word)
    
    return ' '.join(converted_words)


def expand_synonyms(text: str) -> List[str]:
    """
    Expand synonyms to include alternative property terms.
    Returns list of search variations.
    """
    variations = [text]
    text_lower = text.lower()
    
    # Add property type synonyms
    for synonym, standard in PROPERTY_SYNONYMS.items():
        if synonym in text_lower:
            variations.append(text_lower.replace(synonym, standard))
    
    # Add location synonyms
    for nickname, full_name in LOCATION_SYNONYMS.items():
        if nickname in text_lower:
            variations.append(text_lower.replace(nickname, full_name))
    
    return list(set(variations))  # Remove duplicates


def extract_numbers(text: str) -> List[int]:
    """Extract all numeric values from text"""
    return [int(num) for num in re.findall(r'\d+', text)]


def extract_price_range(text: str) -> Dict[str, Optional[float]]:
    """
    Extract price information from text.
    Handles: "50k", "100000", "50-100k", "under 50k", "below 100k"
    """
    price_info = {'min': None, 'max': None}
    
    # Pattern: "50k", "50000", "50,000"
    k_pattern = r'(\d+(?:,\d{3})*(?:\.\d+)?)\s*k'
    regular_pattern = r'(\d+(?:,\d{3})*(?:\.\d+)?)'
    
    # Check for "k" notation (thousands)
    k_matches = re.findall(k_pattern, text.lower())
    if k_matches:
        prices = [float(m.replace(',', '')) * 1000 for m in k_matches]
    else:
        # Regular numbers
        regular_matches = re.findall(regular_pattern, text)
        prices = [float(m.replace(',', '')) for m in regular_matches if len(m) >= 4]
    
    if prices:
        # Check for range indicators
        if 'to' in text or '-' in text or 'between' in text:
            price_info['min'] = min(prices)
            price_info['max'] = max(prices)
        elif 'under' in text or 'below' in text or 'less than' in text:
            price_info['max'] = max(prices)
        elif 'above' in text or 'over' in text or 'more than' in text:
            price_info['min'] = min(prices)
        else:
            # Single price: use as approximate (±20%)
            avg_price = sum(prices) / len(prices)
            price_info['min'] = avg_price * 0.8
            price_info['max'] = avg_price * 1.2
    
    return price_info


def extract_bedrooms_bathrooms(text: str) -> Dict[str, Optional[int]]:
    """Extract bedroom and bathroom counts from text"""
    result = {'bedrooms': None, 'bathrooms': None}
    
    # Patterns for bedrooms
    bed_patterns = [
        r'(\d+)\s*(?:bed|bedroom|br|bdrm)',
        r'(\d+)\s*b(?:ed)?(?:room)?',
    ]
    
    for pattern in bed_patterns:
        match = re.search(pattern, text.lower())
        if match:
            result['bedrooms'] = int(match.group(1))
            break
    
    # Patterns for bathrooms
    bath_patterns = [
        r'(\d+)\s*(?:bath|bathroom)',
        r'(\d+)\s*ba(?:th)?(?:room)?',
    ]
    
    for pattern in bath_patterns:
        match = re.search(pattern, text.lower())
        if match:
            result['bathrooms'] = int(match.group(1))
            break
    
    return result


def extract_property_type(text: str, property_types_choices: List[Tuple[str, str]]) -> Optional[str]:
    """
    Extract property type from text using fuzzy matching.
    Returns property type code if found.
    """
    text_lower = text.lower()
    
    # First check synonyms
    for synonym, standard in PROPERTY_SYNONYMS.items():
        if synonym in text_lower:
            text_lower = text_lower.replace(synonym, standard)
    
    # Try exact match first
    for code, label in property_types_choices:
        if label.lower() in text_lower or code.lower() in text_lower:
            return code
    
    # Fuzzy match property type labels
    type_labels = [label for code, label in property_types_choices]
    match = process.extractOne(
        text_lower,
        type_labels,
        scorer=fuzz.partial_ratio,
        score_cutoff=70
    )
    
    if match:
        # Find the code for this label
        for code, label in property_types_choices:
            if label == match[0]:
                return code
    
    return None


def extract_city(text: str, cities_queryset) -> Optional[str]:
    """
    Extract city name from text using fuzzy matching.
    Returns city name if found.
    """
    text_lower = text.lower()
    
    # First check location synonyms
    for nickname, full_name in LOCATION_SYNONYMS.items():
        if nickname in text_lower:
            text_lower = text_lower.replace(nickname, full_name)
    
    # Get all city names
    city_names = list(cities_queryset.values_list('name', flat=True))
    
    # Try fuzzy matching
    match = process.extractOne(
        text_lower,
        [city.lower() for city in city_names],
        scorer=fuzz.partial_ratio,
        score_cutoff=75
    )
    
    if match:
        # Return the original city name (proper case)
        for city in city_names:
            if city.lower() == match[0]:
                return city
    
    return None


def preprocess_query(query: str) -> Dict[str, any]:
    """
    Comprehensive query preprocessing.
    Returns dictionary with all extracted information.
    """
    # Step 1: Correct spelling
    corrected_query, corrections = correct_spelling(query)
    
    # Step 2: Convert number words
    corrected_query = convert_number_words(corrected_query)
    
    # Step 3: Extract information
    numbers = extract_numbers(corrected_query)
    price_range = extract_price_range(corrected_query)
    bed_bath = extract_bedrooms_bathrooms(corrected_query)
    
    # Step 4: Generate search variations
    variations = expand_synonyms(corrected_query)
    
    return {
        'original': query,
        'corrected': corrected_query,
        'corrections': corrections,
        'variations': variations,
        'numbers': numbers,
        'price_range': price_range,
        'bedrooms': bed_bath['bedrooms'],
        'bathrooms': bed_bath['bathrooms'],
    }