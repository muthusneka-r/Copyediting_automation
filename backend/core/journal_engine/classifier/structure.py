import re
from typing import List, Optional
from journal_engine.dom import DocumentDOM, Section


def is_reference_heading(text: str, style_name: str = "") -> bool:
    clean = re.sub(r'</?[a-zA-Z]+>', '', text).strip()
    clean_lower = clean.lower()
    if not clean or len(clean) > 80:
        return False
    # Do not treat metadata/instructional lines containing colons as reference headings
    # e.g., "Reference style: < Harvard unless otherwise advised >", "Reference: http..."
    if ":" in clean:
        if not re.match(r'^(?:module\s+\d+|chapter\s+\d+|unit\s+\d+|\d+)\s*:\s*(?:references|bibliography|works cited|literature cited)\s*$', clean_lower):
            return False
    # Do not treat full sentences ending with punctuation as headings
    if clean.endswith('.') or clean.endswith(';'):
        return False
    
    # Match standard reference headings with optional chapter/module prefixes or numbers
    ref_pattern = r'^(?:\d+[\.\)]\s*|(?:module|chapter|unit|section)\s+\d+[\.:\s\-]+)?(?:references|bibliography|works cited|literature cited|reference list)(?:\s+and\s+notes)?\s*$'
    if re.match(ref_pattern, clean_lower):
        return True
    
    # Match explicit reference style names only if short and not a full sentence or containing citation brackets
    if style_name and "reference" in style_name.lower():
        if len(clean) < 40 and not any(c in clean for c in ["[", "(", ":", ";", "."]):
            return True
            
    return False


def is_back_matter_heading(text: str, style_name: str = "") -> Optional[str]:
    clean = re.sub(r'</?[a-zA-Z]+>', '', text).strip()
    clean_lower = clean.lower()
    if not clean or len(clean) > 80:
        return None
    if clean.endswith('.') or clean.endswith(';'):
        return None
    
    if is_reference_heading(clean, style_name):
        return "references"
    
    # Acknowledgements
    if re.match(r'^(?:\d+[\.\)]\s*)?acknowledg(?:e)?ments?\s*$', clean_lower) or ("acknowledg" in style_name.lower() and len(clean) < 40):
        return "acknowledgements"
        
    # Conflict / Declaration of interest
    if re.match(r'^(?:\d+[\.\)]\s*)?(?:declaration\s+of\s+)?conflicting\s+interests?\s*$', clean_lower) or re.match(r'^(?:\d+[\.\)]\s*)?conflict\s+of\s+interest\s*$', clean_lower):
        return "conflict"
        
    # Funding
    if re.match(r'^(?:\d+[\.\)]\s*)?funding(?:\s+information)?\s*$', clean_lower) or re.match(r'^(?:\d+[\.\)]\s*)?financial\s+support\s*$', clean_lower):
        return "funding"
        
    # Appendix / Annex
    if re.match(r'^(?:\d+[\.\)]\s*)?(?:appendix|annex)(?:\s+[a-z0-9]+)?(?:\s*[:\-].*)?$', clean_lower):
        return "appendix"
        
    return None


class StructureClassifier:
    is_reference_heading = staticmethod(is_reference_heading)
    is_back_matter_heading = staticmethod(is_back_matter_heading)

    def __init__(self):
        self.back_matter_markers = ["acknowledgement", "acknowledgments", "funding", "conflict of interest", "declaration", "references", "appendix"]
        self.abstract_markers = ["abstract", "<abs>"]
        self.non_title_submission_prefixes = ["submission to", "via email", "manuscript", "draft"]

    def classify(self, dom: DocumentDOM) -> DocumentDOM:
        """Categorize raw paragraphs into front, body, and back matter semantically."""
        current_section = "front"
        current_back_subsection = None
        body_sections: List[Section] = []
        current_body_section = None
        
        collecting_authors = False
        saw_abstract = False
        
        for idx, p in enumerate(dom.raw_paragraphs):
            text_strip = p.text.strip()
            if not text_strip:
                continue
            text_lower = text_strip.lower()
            clean_text = re.sub(r'</?[a-zA-Z]+>', '', text_strip).strip()
            clean_lower = clean_text.lower()
            style_name = p.style_name or ""
            style_lower = style_name.lower()
            
            is_bold_heading = bool(p.runs and any(r.is_bold for r in p.runs) and len(text_strip.split()) < 10 and not text_strip.endswith('.'))
            is_style_heading = bool(style_lower and any(h in style_lower for h in ["heading", "h1", "h2", "h3", "h4", "h5", "h6"]))
            is_heading_candidate = bool(p.is_heading or is_bold_heading or is_style_heading)
            
            # Check for back-matter entry point (only when in body section, or on explicit reference headings)
            bm_heading_type = self.is_back_matter_heading(clean_text, style_name)
            if current_section == "body":
                if bm_heading_type:
                    current_section = "back"
                    current_back_subsection = bm_heading_type
                    p.is_heading = True
                    if p.heading_level is None:
                        p.heading_level = 1
                    if bm_heading_type == "references":
                        continue
            elif current_section == "front":
                if bm_heading_type == "references":
                    current_section = "back"
                    current_back_subsection = "references"
                    p.is_heading = True
                    if p.heading_level is None:
                        p.heading_level = 1
                    continue

            # ── 1. Front Matter Extraction ──
            if current_section == "front":
                # Check for submission / email cover lines that are not part of article title
                if any(clean_lower.startswith(pref) for pref in self.non_title_submission_prefixes):
                    continue

                # Front matter Acknowledgement (some authors place it before abstract)
                if clean_lower.startswith("acknowledgement"):
                    dom.back_matter.acknowledgements = text_strip
                    collecting_authors = False
                    saw_acknowledgement = True
                    continue
                elif 'saw_acknowledgement' in locals() and saw_acknowledgement and not saw_abstract and not any(clean_lower.startswith(m) for m in self.abstract_markers):
                    if not dom.back_matter.acknowledgements or len(dom.back_matter.acknowledgements) < len(text_strip):
                        dom.back_matter.acknowledgements = text_strip
                    saw_acknowledgement = False
                    continue

                # Abstract detection
                if any(clean_lower.startswith(m) for m in self.abstract_markers):
                    saw_abstract = True
                    saw_acknowledgement = False
                    collecting_authors = False
                    # Extract body of abstract if header is on its own line or combined
                    if ":" in text_strip and len(text_strip.split()) > 10:
                        dom.front_matter.abstract = text_strip.split(":", 1)[1].strip()
                    elif len(text_strip.split()) > 10:
                        dom.front_matter.abstract = text_strip
                    continue
                elif saw_abstract and not dom.front_matter.abstract:
                    dom.front_matter.abstract = text_strip
                    continue

                # Keywords detection
                if clean_lower.startswith("keyword") or clean_lower.startswith("<kw>"):
                    kw_content = re.sub(r'^keywords?:\s*', '', clean_text, flags=re.IGNORECASE)
                    kw_content = re.sub(r'</?kw>', '', kw_content, flags=re.IGNORECASE).strip()
                    dom.front_matter.keywords = [k.strip() for k in re.split(r'[,;]', kw_content) if k.strip()]
                    continue

                # Heading detection marks transition from front matter to body
                # If we have title (and abstract, or a structured heading like H1/H2), a heading starts the body
                if (dom.front_matter.title and (saw_abstract or is_style_heading or idx >= 4)) and is_heading_candidate:
                    current_section = "body"
                    p.is_heading = True
                    current_body_section = Section(title=text_strip, paragraphs=[])
                    body_sections.append(current_body_section)
                    continue

                # Title detection
                if not dom.front_matter.title:
                    is_title_style = style_lower and "title" in style_lower
                    is_h1_near_top = is_style_heading and idx < 10
                    is_bold_title = is_bold_heading and idx < 10
                    is_xml_title = text_strip.startswith("<AT>")
                    
                    is_meta_line = any(x in clean_lower for x in ["university", "department", "institute", "@", "author", "abstract"])
                    
                    if (is_title_style or is_h1_near_top or is_bold_title or is_xml_title) and not is_meta_line:
                        dom.front_matter.title = clean_text
                        continue

                # Author header or author entries
                if clean_lower.startswith("author") and ":" in clean_lower:
                    collecting_authors = True
                    # If authors are listed on the same line after 'Authors:'
                    after_colon = clean_text.split(":", 1)[1].strip()
                    if after_colon:
                        dom.front_matter.authors.extend([a.strip() for a in re.split(r'[,;]', after_colon) if a.strip()])
                    continue

                if collecting_authors:
                    # Parse author lines before abstract/acknowledgement/heading
                    if any(clean_lower.startswith(m) for m in ["abstract", "acknowledgement", "introduction"]) or is_heading_candidate:
                        collecting_authors = False
                    else:
                        line = clean_text
                        aff_match = re.search(r'\(([^)]+)\)', line)
                        aff = aff_match.group(1).strip() if aff_match else ""
                        
                        email_match = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', line)
                        email = email_match.group(0) if email_match else ""
                        
                        auth_part = re.split(r'\(|-|@', line)[0].strip()
                        if auth_part and not re.match(r'^authors?\s*:?$', auth_part, flags=re.IGNORECASE) and len(auth_part.split()) <= 6:
                            dom.front_matter.authors.append(auth_part)
                        if aff and aff not in dom.front_matter.affiliations:
                            dom.front_matter.affiliations.append(aff)
                        if email or "corresponding author" in clean_lower:
                            dom.front_matter.corresponding_author = {
                                "author": auth_part,
                                "email": email,
                                "raw": line
                            }
                        continue

            # ── 2. Body Matter Extraction ──
            elif current_section == "body":
                if bm_heading_type:
                    current_section = "back"
                    current_back_subsection = bm_heading_type
                    p.is_heading = True
                    if p.heading_level is None:
                        p.heading_level = 1
                    if bm_heading_type == "references":
                        continue
                elif is_heading_candidate:
                    p.is_heading = True
                    if p.heading_level is None:
                        p.heading_level = 1
                    current_body_section = Section(title=text_strip, paragraphs=[])
                    body_sections.append(current_body_section)
                else:
                    if current_body_section is not None:
                        current_body_section.paragraphs.append(p)

            # ── 3. Back Matter Extraction ──
            elif current_section == "back":
                # Check if this paragraph is a new heading that exits back matter or switches subsections
                if is_heading_candidate:
                    if bm_heading_type:
                        current_back_subsection = bm_heading_type
                        p.is_heading = True
                        if p.heading_level is None:
                            p.heading_level = 1
                        if bm_heading_type == "references":
                            continue
                    else:
                        # Non-back-matter heading: return to body section
                        current_section = "body"
                        current_back_subsection = None
                        p.is_heading = True
                        if p.heading_level is None:
                            p.heading_level = 1
                        current_body_section = Section(title=text_strip, paragraphs=[])
                        body_sections.append(current_body_section)
                        continue

                # Route paragraph content to the active back-matter subsection
                if current_back_subsection == "references":
                    if not p.source.startswith("table:") and not self.is_reference_heading(clean_text, style_name):
                        p.is_reference = True
                        dom.back_matter.references.append(text_strip)
                elif current_back_subsection == "acknowledgements" or clean_lower.startswith("acknowledgement"):
                    dom.back_matter.acknowledgements = text_strip
                elif current_back_subsection == "conflict" or "conflict" in clean_lower or "interest" in clean_lower:
                    dom.back_matter.declaration_of_conflicting_interests = text_strip
                elif current_back_subsection == "funding" or clean_lower.startswith("funding"):
                    dom.back_matter.funding = text_strip
                elif current_back_subsection == "appendix":
                    # Append appendix paragraphs to body or current section if present
                    if current_body_section is not None:
                        current_body_section.paragraphs.append(p)

        dom.body = body_sections

        # ── 4. Fallback Discovery for Metadata elsewhere in the manuscript ──
        # If any core metadata item was not discovered in the initial front section,
        # scan the entire manuscript (e.g. footnotes, end of manuscript, tables)
        # so it is not incorrectly flagged as missing.
        if not dom.front_matter.abstract:
            for p in dom.raw_paragraphs:
                txt = p.text.strip()
                if not txt:
                    continue
                clean_t = re.sub(r'</?[a-zA-Z]+>', '', txt).strip()
                clean_l = clean_t.lower()
                if any(clean_l.startswith(m) for m in self.abstract_markers) or "abstract" in p.style_name.lower():
                    if ":" in clean_t and len(clean_t.split()) > 10:
                        dom.front_matter.abstract = clean_t.split(":", 1)[1].strip()
                    elif len(clean_t.split()) > 10:
                        dom.front_matter.abstract = clean_t
                    break

        if not dom.front_matter.keywords:
            for p in dom.raw_paragraphs:
                txt = p.text.strip()
                if not txt:
                    continue
                clean_t = re.sub(r'</?[a-zA-Z]+>', '', txt).strip()
                clean_l = clean_t.lower()
                if clean_l.startswith("keyword") or clean_l.startswith("<kw>") or clean_l.startswith("key word") or clean_l.startswith("index terms"):
                    kw_content = re.sub(r'^(?:keywords?|key\s+words?|index\s+terms?):\s*', '', clean_t, flags=re.IGNORECASE)
                    kw_content = re.sub(r'</?kw>', '', kw_content, flags=re.IGNORECASE).strip()
                    kws = [k.strip() for k in re.split(r'[,;]', kw_content) if k.strip()]
                    if kws:
                        dom.front_matter.keywords = kws
                        break

        if not dom.front_matter.affiliations:
            aff_keywords = ["university", "department of", "faculty of", "school of", "college of", "institute of", "institute for", "laboratory", "hospital", "centre for", "center for", "polytechnic"]
            for p in dom.raw_paragraphs:
                txt = p.text.strip()
                if not txt:
                    continue
                clean_t = re.sub(r'</?[a-zA-Z]+>', '', txt).strip()
                clean_l = clean_t.lower()
                if "<affl>" in txt.lower():
                    aff_matches = re.findall(r'<affl>(.*?)</affl>', txt, re.IGNORECASE)
                    if aff_matches:
                        for am in aff_matches:
                            if am.strip() and am.strip() not in dom.front_matter.affiliations:
                                dom.front_matter.affiliations.append(am.strip())
                        break
                if clean_l.startswith("affiliation:") or clean_l.startswith("affiliations:"):
                    after_col = clean_t.split(":", 1)[1].strip()
                    if after_col:
                        dom.front_matter.affiliations.append(after_col)
                        break
                if any(ak in clean_l for ak in aff_keywords) and len(clean_t.split()) < 35:
                    aff_match = re.search(r'\(([^)]+)\)', clean_t)
                    if aff_match and any(ak in aff_match.group(1).lower() for ak in aff_keywords):
                        dom.front_matter.affiliations.append(aff_match.group(1).strip())
                        break
                    elif any(ak in clean_l for ak in ["department of", "university", "faculty of", "institute of", "school of"]):
                        dom.front_matter.affiliations.append(clean_t)
                        break

        return dom

