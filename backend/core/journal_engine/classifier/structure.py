import re
from typing import List
from journal_engine.dom import DocumentDOM, Section


class StructureClassifier:
    def __init__(self):
        self.back_matter_markers = ["acknowledgement", "acknowledgments", "funding", "conflict of interest", "declaration", "references", "appendix"]
        self.abstract_markers = ["abstract", "<abs>"]
        self.non_title_submission_prefixes = ["submission to", "via email", "manuscript", "draft"]

    def classify(self, dom: DocumentDOM) -> DocumentDOM:
        """Categorize raw paragraphs into front, body, and back matter semantically."""
        current_section = "front"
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
            
            # Check for back-matter entry point (only when in body section, or on explicit reference headings)
            if current_section == "body":
                if any(clean_lower.startswith(m) for m in self.back_matter_markers) or "reference" in p.style_name.lower():
                    current_section = "back"
            elif clean_lower.startswith("reference") or "reference" in p.style_name.lower():
                current_section = "back"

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
                is_bold_heading = (p.runs and any(r.is_bold for r in p.runs) and len(text_strip.split()) < 10)
                is_style_heading = bool(p.style_name and "heading" in p.style_name.lower())
                
                # If we already have title and abstract, a heading signals the start of the body
                if (dom.front_matter.title and saw_abstract) and (p.is_heading or is_bold_heading or is_style_heading):
                    current_section = "body"
                    p.is_heading = True
                    current_body_section = Section(title=text_strip, paragraphs=[])
                    body_sections.append(current_body_section)
                    continue

                # Title detection
                if not dom.front_matter.title:
                    is_title_style = p.style_name and "title" in p.style_name.lower()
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
                    if any(clean_lower.startswith(m) for m in ["abstract", "acknowledgement", "introduction"]) or p.is_heading or is_style_heading:
                        collecting_authors = False
                    else:
                        # Extract author name and affiliation from lines like "Katrin Kohl (York University, Canada) - corresponding author kkohl@edu.yorku.ca"
                        # Or clean XML tags
                        line = clean_text
                        aff_match = re.search(r'\(([^)]+)\)', line)
                        aff = aff_match.group(1).strip() if aff_match else ""
                        
                        email_match = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', line)
                        email = email_match.group(0) if email_match else ""
                        
                        # Author name is before the parentheses or dash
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
                if any(clean_lower.startswith(m) for m in self.back_matter_markers):
                    current_section = "back"
                elif p.is_heading or (p.runs and any(r.is_bold for r in p.runs) and len(text_strip.split()) < 10 and not text_strip.endswith('.')):
                    p.is_heading = True
                    current_body_section = Section(title=text_strip, paragraphs=[])
                    body_sections.append(current_body_section)
                else:
                    if current_body_section is not None:
                        current_body_section.paragraphs.append(p)

            # ── 3. Back Matter Extraction ──
            if current_section == "back":
                if clean_lower.startswith("reference"):
                    dom.back_matter.references.append(text_strip)
                elif clean_lower.startswith("acknowledgement"):
                    dom.back_matter.acknowledgements = text_strip
                elif "conflict" in clean_lower or "interest" in clean_lower:
                    dom.back_matter.declaration_of_conflicting_interests = text_strip
                elif clean_lower.startswith("funding"):
                    dom.back_matter.funding = text_strip
                elif dom.back_matter.references:
                    # Subsequent paragraphs in references section are reference entries
                    dom.back_matter.references.append(text_strip)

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

