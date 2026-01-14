"""
Dynamic AI response generator for search results.
Creates context-aware, friendly messages that vary based on search context.
"""

import random
from typing import Dict, List


class AIResponseGenerator:
    """Generates dynamic, context-aware AI responses for property search results"""
    
    # Greeting variations
    GREETINGS = [
        "Hey {name}! 👋",
        "Hi {name}! ✨",
        "Hello {name}! 🌟",
        "Hey there, {name}! 😊",
        "Hi {name}! Great to see you! 👋",
    ]
    
    GREETINGS_ANONYMOUS = [
        "Hey there! 👋",
        "Hi! ✨",
        "Hello! 🌟",
        "Hey! 😊",
        "Hi there! 👋",
        "Welcome! ✨",
    ]
    
    # Search acknowledgment templates
    SEARCH_ACKNOWLEDGMENTS = [
        "Looking for {query}? Smart choice!",
        "Searching for {query}... Got it!",
        "So you want {query}? Let me find that for you!",
        "Perfect! {query} coming right up!",
        "I'm on it! Searching for {query}...",
        "{query}? I love that choice!",
    ]
    
    # Results found templates
    RESULTS_FOUND = [
        "Awesome news! 🎉 Found {count} {properties} that match perfectly!",
        "Great news! ✨ I found {count} amazing {properties} for you!",
        "Yay! 🏡 Discovered {count} {properties} that fit what you're looking for!",
        "Jackpot! 🎯 {count} {properties} match your criteria!",
        "Success! 🌟 Found {count} fantastic {properties}!",
        "You're in luck! 🍀 {count} {properties} are waiting for you!",
    ]
    
    # No results templates
    NO_RESULTS = [
        "Hmm... 🤔 I couldn't find anything matching exactly that.",
        "Oops! 😅 No properties match that search right now.",
        "Ah, nothing quite fits those criteria at the moment. 🤷",
        "Hmm... 🔍 I looked everywhere but came up empty.",
        "No luck this time! 😕 Nothing matches that exact search.",
    ]
    
    # Suggestions for no results
    NO_RESULTS_SUGGESTIONS = [
        "Try adjusting your search a bit - maybe fewer specifics?",
        "How about trying a different location or price range?",
        "Want to try searching with fewer requirements?",
        "Maybe broaden your search criteria a little?",
        "Try removing some filters and see what pops up!",
    ]
    
    # Property highlight templates
    HIGHLIGHTS = {
        'bedrooms': [
            "Most have {value} bedrooms - just what you wanted! 🛏️",
            "Perfect! Found several with {value} bedrooms! 🛏️",
            "Great news on the {value} bedroom properties! 🛏️",
        ],
        'price': [
            "Prices range from {min} to {max} - good variety! 💰",
            "Found options between {min} and {max}! 💵",
            "Price-wise, we've got {min} to {max}! 💸",
        ],
        'location': [
            "Found some gems in {value}! 📍",
            "{value} has some great options! 🗺️",
            "Nice properties in {value}! 🌆",
        ],
        'type': [
            "Some beautiful {value} in the mix! 🏠",
            "Found several {value} that look amazing! 🏡",
            "Great {value} available! 🏘️",
        ],
    }
    
    # Call to action templates
    CALL_TO_ACTION = [
        "Click any property to see full details and book a viewing! 📅",
        "Want to see more? Open any property for full info! 👀",
        "Tap any property to check it out and schedule a tour! 🚗",
        "Check them out! Click for details and booking options! 📱",
        "Ready to explore? Click any property for the full scoop! 🔍",
    ]
    
    # Tips and help
    TIPS = [
        "💡 Tip: Try searching with just the basics like '2 bedroom Nairobi'",
        "💡 Pro tip: Include your budget for better matches! Like '50k 2 bedroom'",
        "💡 Did you know? You can search by neighborhood names too!",
        "💡 Tip: Mention amenities you want - 'parking', 'gym', 'pool', etc.",
        "💡 Quick tip: The more specific, the better the results!",
    ]
    
    @staticmethod
    def generate_messages(
        user_name: str,
        is_authenticated: bool,
        total_results: int,
        search_query: str,
        corrected_query: str,
        corrections: List[str],
        extracted_info: Dict,
        property_highlights: Dict = None
    ) -> List[str]:
        """
        Generate dynamic AI response messages based on search context.
        
        Args:
            user_name: User's first name (if authenticated)
            is_authenticated: Whether user is logged in
            total_results: Number of properties found
            search_query: Original search query
            corrected_query: Spell-corrected query
            corrections: List of spelling corrections made
            extracted_info: Dictionary with extracted search parameters
            property_highlights: Optional highlights from results
            
        Returns:
            List of messages to display with typing effect
        """
        messages = []
        
        # 1. Greeting
        if is_authenticated and user_name:
            greeting = random.choice(AIResponseGenerator.GREETINGS).format(name=user_name)
        else:
            greeting = random.choice(AIResponseGenerator.GREETINGS_ANONYMOUS)
        messages.append(greeting)
        
        # 2. Acknowledge search (show what we understood)
        if corrected_query != search_query and corrections:
            # Show corrections made
            messages.append(f"I understood: \"{corrected_query}\" 🔄")
        else:
            # Acknowledge search
            search_ack = random.choice(AIResponseGenerator.SEARCH_ACKNOWLEDGMENTS)
            messages.append(search_ack.format(query=corrected_query))
        
        # 3. Results announcement
        if total_results == 0:
            # No results
            messages.append(random.choice(AIResponseGenerator.NO_RESULTS))
            messages.append(random.choice(AIResponseGenerator.NO_RESULTS_SUGGESTIONS))
            messages.append(random.choice(AIResponseGenerator.TIPS))
        else:
            # Results found
            properties_word = "property" if total_results == 1 else "properties"
            result_msg = random.choice(AIResponseGenerator.RESULTS_FOUND)
            messages.append(result_msg.format(count=total_results, properties=properties_word))
            
            # 4. Add highlights if available
            if property_highlights:
                highlight_msgs = AIResponseGenerator._generate_highlights(property_highlights)
                if highlight_msgs:
                    messages.extend(highlight_msgs[:2])  # Max 2 highlights
            
            # 5. Call to action
            messages.append(random.choice(AIResponseGenerator.CALL_TO_ACTION))
            
            # 6. Optional tip (50% chance)
            if random.random() > 0.5:
                messages.append(random.choice(AIResponseGenerator.TIPS))
        
        return messages
    
    @staticmethod
    def _generate_highlights(highlights: Dict) -> List[str]:
        """Generate highlight messages from property data"""
        msgs = []
        
        if 'bedrooms' in highlights and highlights['bedrooms']:
            template = random.choice(AIResponseGenerator.HIGHLIGHTS['bedrooms'])
            msgs.append(template.format(value=highlights['bedrooms']))
        
        if 'price_range' in highlights and highlights['price_range']:
            template = random.choice(AIResponseGenerator.HIGHLIGHTS['price'])
            price_range = highlights['price_range']
            msgs.append(template.format(
                min=f"KSH {price_range['min']:,.0f}",
                max=f"KSH {price_range['max']:,.0f}"
            ))
        
        if 'location' in highlights and highlights['location']:
            template = random.choice(AIResponseGenerator.HIGHLIGHTS['location'])
            msgs.append(template.format(value=highlights['location']))
        
        if 'type' in highlights and highlights['type']:
            template = random.choice(AIResponseGenerator.HIGHLIGHTS['type'])
            msgs.append(template.format(value=highlights['type']))
        
        return msgs
    
    @staticmethod
    def generate_simple_message(total_results: int, search_query: str) -> List[str]:
        """Generate simple fallback messages if detailed generation fails"""
        if total_results == 0:
            return [
                "Hmm... 🤔",
                f"No properties found for \"{search_query}\"",
                "Try adjusting your search and give it another shot! 🔍"
            ]
        else:
            properties_word = "property" if total_results == 1 else "properties"
            return [
                "Found something! ✨",
                f"{total_results} {properties_word} match your search!",
                "Click any property to see more details! 👀"
            ]