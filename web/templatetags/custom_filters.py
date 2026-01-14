from django import template
from urllib.parse import urlparse, parse_qs
import re
register = template.Library()


@register.filter
def compact_number(value):
    try:
        value = int(value)
    except (ValueError, TypeError):
        return value  # Return the original value if it can't be converted to an integer.

    if value <= 99999999:  # Numbers less than or equal to 99,999,999
        return f"{value:,}"  # Add commas
    elif value < 1000000000:
        return f"{value // 1000000}M"  # Compact representation for millions
    else:
        return f"{value // 1000000000}B"  # Compact representation for billions

@register.filter
def split(value, delimiter=","):
    """
    Splits the string by the given delimiter.
    If value is not a string, return it unchanged.
    """
    if isinstance(value, str):
        return value.split(delimiter)
    return value


def _youtube_id(url: str) -> str:
    if not url:
        return ""
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower()

        if host in ("youtu.be",):
            return p.path.lstrip("/")

        if "youtube.com" in host:
            # /watch?v=ID
            if p.path == "/watch":
                return parse_qs(p.query).get("v", [""])[0]
            # /embed/ID
            if p.path.startswith("/embed/"):
                return p.path.split("/")[2]
            # /shorts/ID
            if p.path.startswith("/shorts/"):
                return p.path.split("/")[2]
    except Exception:
        pass
    return ""


@register.filter
def youtube_embed(url):
    """Convert YouTube URL to embed format"""
    if not url:
        return ''
    
    # Extract video ID from various YouTube URL formats
    patterns = [
        r'(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/)([^&\?\/]+)',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            video_id = match.group(1)
            return f'https://www.youtube.com/embed/{video_id}?autoplay=1'
    
    return url

@register.filter
def youtube_thumb(url):
    """Get YouTube thumbnail URL"""
    if not url:
        return ''
    
    patterns = [
        r'(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/)([^&\?\/]+)',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            video_id = match.group(1)
            return f'https://img.youtube.com/vi/{video_id}/hqdefault.jpg'
    
    return ''

@register.filter
def extract_youtube_id(url):
    """Extract YouTube video ID from various URL formats"""
    if not url:
        return ''
    
    # More comprehensive pattern matching
    patterns = [
        r'(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/)([a-zA-Z0-9_-]{11})',
        r'youtube\.com\/shorts\/([a-zA-Z0-9_-]{11})',
        r'(?:v=|youtu\.be\/|embed\/)([a-zA-Z0-9_-]{11})'
    ]
    
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    
    # If no match found, try to extract any potential video ID
    # This handles cases where URLs might have additional parameters
    if 'youtube.com' in url or 'youtu.be' in url:
        # Try to find any 11-character video ID in the URL
        video_id_match = re.search(r'[a-zA-Z0-9_-]{11}', url)
        if video_id_match:
            return video_id_match.group(0)
    
    return ''
