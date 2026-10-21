import re
from typing import List, Dict, Any, Tuple, Optional
from journal_engine.dom import FrontMatter

class MetadataValidator:
    def __init__(self):
        self.salutations = ["Dr", "Dr.", "Mr", "Mr.", "Mrs", "Mrs.", "Prof", "Prof.", "Professor"]
        self.affiliation_remove_keywords = ["Street", "Road", "Building", "Fax", "Phone", "Postal Code", "St.", "Rd.", "Tel", "Mob", "Pin code", "Zip code"]

    def validate_title(self, title: str) -> Tuple[str, List[str]]:
        errors = []
        corrected_title = title.strip()
        
        if corrected_title.endswith("."):
            corrected_title = corrected_title[:-1]
            errors.append("Title ended with a period. Period removed.")
            
        # Basic Title Case Check (simplified)
        words = corrected_title.split()
        if not all(w[0].isupper() or w.lower() in ["a", "an", "the", "and", "but", "or", "for", "nor", "on", "at", "to", "from", "by", "with", "without"] for w in words if w):
            errors.append("Title may not be in Title Case.")

        return corrected_title, errors

    def validate_authors(self, authors: List[str]) -> Tuple[List[str], List[str]]:
        errors = []
        corrected_authors = []
        for author in authors:
            original = author
            # Remove salutations
            for sal in self.salutations:
                if author.startswith(f"{sal} "):
                    author = author[len(sal)+1:].strip()
                    errors.append(f"Removed salutation '{sal}' from author '{original}'.")
            corrected_authors.append(author)
        return corrected_authors, errors

    def validate_affiliations(self, affiliations: List[str]) -> Tuple[List[str], List[str]]:
        errors = []
        corrected = []
        for aff in affiliations:
            original = aff
            # Affiliation might not have commas if poorly formatted, but we split by comma.
            parts = [p.strip() for p in aff.split(',')]
            filtered_parts = []
            for p in parts:
                # Remove street numbers, zip codes (any sequence of 5+ digits not a year)
                p = re.sub(r'\b\d{5,}\b', '', p).strip()
                if any(kw.lower() in p.lower() for kw in self.affiliation_remove_keywords):
                    errors.append(f"Removed '{p}' from affiliation due to invalid keyword.")
                elif p:
                    filtered_parts.append(p)
                    
            corrected_aff = ", ".join(filtered_parts)
            if corrected_aff.endswith("."):
                corrected_aff = corrected_aff[:-1]
                
            corrected.append(corrected_aff)
        return corrected, errors

    def validate(self, front_matter: FrontMatter, profile: Optional[Dict[str, Any]] = None) -> Tuple[FrontMatter, List[str]]:
        """Validate and auto-fix front matter where possible."""
        all_errors = []
        profile = profile or {}
        
        if front_matter.title:
            corrected_title, errors = self.validate_title(front_matter.title)
            front_matter.title = corrected_title
            all_errors.extend(errors)
            
        if front_matter.authors:
            corrected_authors, errors = self.validate_authors(front_matter.authors)
            front_matter.authors = corrected_authors
            all_errors.extend(errors)
            
        is_courseware = profile.get("document_type") == "courseware" or "unisc" in profile.get("publisher", "").lower()

        require_affil = profile.get("require_affiliations")
        if require_affil is None:
            require_affil = not is_courseware

        if front_matter.affiliations:
            corrected_aff, errors = self.validate_affiliations(front_matter.affiliations)
            front_matter.affiliations = corrected_aff
            all_errors.extend(errors)
        elif require_affil:
            all_errors.append("MISSING_AFFILIATION")
            
        # Abstract Word Count check from profile
        require_abs = profile.get("require_abstract")
        if require_abs is None:
            require_abs = not is_courseware

        if require_abs:
            abs_min = profile.get("abstract_min_words", 150)
            abs_max = profile.get("abstract_max_words", 250)
            if front_matter.abstract:
                word_count = len(front_matter.abstract.split())
                if word_count < abs_min or word_count > abs_max:
                    all_errors.append(f"ABSTRACT_WORD_COUNT:{word_count}")
            else:
                all_errors.append("MISSING_ABSTRACT")
            
        # Keyword check from profile
        require_kw = profile.get("require_keywords")
        if require_kw is None:
            require_kw = not is_courseware

        if require_kw:
            kw_min = profile.get("keywords_min", 4)
            kw_max = profile.get("keywords_max", 8)
            if front_matter.keywords:
                kw_count = len(front_matter.keywords)
                if kw_count < kw_min or kw_count > kw_max:
                    all_errors.append(f"KEYWORD_COUNT:{kw_count}")
            else:
                all_errors.append("MISSING_KEYWORDS")

        return front_matter, all_errors
