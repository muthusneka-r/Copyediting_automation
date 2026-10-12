import os
import sys
import tempfile
import docx
import pytest

# Ensure src/ is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
import django
django.setup()

from journal_engine.dom import DocumentDOM, FrontMatter, Paragraph, Run
from journal_engine.core.orchestrator import EditorialOrchestrator
from journal_engine.checkers.front_matter import FrontMatterChecker
from journal_engine.classifier.structure import StructureClassifier
from journal_engine.parser.docx_parser import DocxParser
import journal_engine.checkers  # Register all checkers


class TestDocumentMetadataValidation:
    def test_missing_metadata_flags_once_with_document_level(self):
        """Verify that when metadata is completely missing, issues and queries are flagged
        exactly once per document, with para_index = -1 and is_document_level = True."""
        dom = DocumentDOM()
        dom.front_matter = FrontMatter(
            title="A Sample Title for the Manuscript",
            authors=["Alice Walker"],
            affiliations=[],
            abstract="",
            keywords=[]
        )
        # Add body paragraphs
        for i in range(5):
            dom.raw_paragraphs.append(Paragraph(
                id=f"p_{i}",
                text=f"Body paragraph {i} discussing the experiment and results.",
                runs=[Run(text=f"Body paragraph {i} discussing the experiment and results.")],
                source="body",
                docx_para_index=i,
                style_name="Normal"
            ))

        profile = {
            "publisher": "Test Publisher",
            "checkers": ["front_matter"]
        }
        orchestrator = EditorialOrchestrator(profile)
        issues, queries, notes, score = orchestrator.run_pipeline(dom)

        missing_rules = [i.rule_id for i in issues if i.rule_id in ("MISSING_AFFILIATION", "MISSING_ABSTRACT", "MISSING_KEYWORDS")]
        assert "MISSING_AFFILIATION" in missing_rules
        assert "MISSING_ABSTRACT" in missing_rules
        assert "MISSING_KEYWORDS" in missing_rules

        # Ensure each missing rule appears exactly once
        assert missing_rules.count("MISSING_AFFILIATION") == 1
        assert missing_rules.count("MISSING_ABSTRACT") == 1
        assert missing_rules.count("MISSING_KEYWORDS") == 1

        # Check document-level attributes on issues
        for issue in issues:
            if issue.rule_id in ("MISSING_AFFILIATION", "MISSING_ABSTRACT", "MISSING_KEYWORDS"):
                assert issue.para_index == -1
                assert issue.is_document_level is True

        # Check author queries generated (case-insensitive term search)
        missing_queries = [q for q in queries if any(term in q.text.lower() for term in ("affiliation", "abstract", "keyword"))]
        assert len(missing_queries) == 3

        for query in missing_queries:
            assert query.para_index == -1
            assert query.is_document_level is True

    def test_metadata_in_core_properties_not_flagged(self):
        """Verify that metadata present in document_metadata (core DOCX properties) is recognized."""
        dom = DocumentDOM()
        dom.front_matter = FrontMatter(
            title="A Sample Title",
            authors=["Alice Walker"],
            affiliations=[],
            abstract="",
            keywords=[]
        )
        # Keywords present in document metadata properties
        dom.document_metadata = {
            "keywords": "artificial intelligence, machine learning, neural networks"
        }
        dom.raw_paragraphs.append(Paragraph(
            id="p_0",
            text="Body text without explicit keywords paragraph.",
            runs=[Run(text="Body text without explicit keywords paragraph.")],
            source="body",
            docx_para_index=0,
            style_name="Normal"
        ))

        checker = FrontMatterChecker()
        issues = checker.check(dom, {})

        flagged_rules = [i.rule_id for i in issues]
        assert "MISSING_KEYWORDS" not in flagged_rules
        assert "MISSING_AFFILIATION" in flagged_rules
        assert "MISSING_ABSTRACT" in flagged_rules

    def test_metadata_found_elsewhere_in_manuscript_not_flagged(self):
        """Verify that affiliation or abstract located outside front matter blocks are detected."""
        dom = DocumentDOM()
        dom.front_matter = FrontMatter(
            title="A Sample Title",
            authors=["Alice Walker"],
            affiliations=[],
            abstract="",
            keywords=[]
        )
        # Affiliation, abstract, and keywords embedded in body paragraphs
        dom.raw_paragraphs.append(Paragraph(
            id="p_0",
            text="Introduction to the topic.",
            runs=[Run(text="Introduction to the topic.")],
            source="body",
            docx_para_index=0,
            style_name="Normal"
        ))
        dom.raw_paragraphs.append(Paragraph(
            id="p_1",
            text="Department of Computer Science, Stanford University, Stanford, CA, USA",
            runs=[Run(text="Department of Computer Science, Stanford University, Stanford, CA, USA")],
            source="body",
            docx_para_index=1,
            style_name="Normal"
        ))
        dom.raw_paragraphs.append(Paragraph(
            id="p_2",
            text="Abstract: In this work, we propose a novel approach for document validation and automated styling.",
            runs=[Run(text="Abstract: In this work, we propose a novel approach for document validation and automated styling.")],
            source="body",
            docx_para_index=2,
            style_name="Normal"
        ))
        dom.raw_paragraphs.append(Paragraph(
            id="p_3",
            text="Keywords: NLP, deep learning, copyediting",
            runs=[Run(text="Keywords: NLP, deep learning, copyediting")],
            source="body",
            docx_para_index=3,
            style_name="Normal"
        ))

        checker = FrontMatterChecker()
        issues = checker.check(dom, {})

        flagged_rules = [i.rule_id for i in issues]
        assert "MISSING_AFFILIATION" not in flagged_rules
        assert "MISSING_ABSTRACT" not in flagged_rules
        assert "MISSING_KEYWORDS" not in flagged_rules

    def test_structure_classifier_fallback_scan(self):
        """Verify StructureClassifier.classify detects affiliations/abstract/keywords from paragraphs."""
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            Paragraph(id="p_0", text="Paper Title", runs=[], source="body", docx_para_index=0, style_name="Normal"),
            Paragraph(id="p_1", text="Jane Doe", runs=[], source="body", docx_para_index=1, style_name="Normal"),
            Paragraph(id="p_2", text="School of Computing, National University, Singapore", runs=[], source="body", docx_para_index=2, style_name="Normal"),
            Paragraph(id="p_3", text="Keywords: AI, Machine Learning", runs=[], source="body", docx_para_index=3, style_name="Normal"),
        ]

        classifier = StructureClassifier()
        classifier.classify(dom)

        assert dom.front_matter is not None
        assert len(dom.front_matter.affiliations) >= 1
        assert any("National University" in aff for aff in dom.front_matter.affiliations)
        assert len(dom.front_matter.keywords) >= 1

    def test_docx_parser_extracts_core_properties(self):
        """Verify DocxParser extracts core properties into document_metadata."""
        doc = docx.Document()
        doc.core_properties.title = "Core Property Title"
        doc.core_properties.author = "Core Author"
        doc.core_properties.keywords = "Core, Keywords"
        doc.add_paragraph("Sample body paragraph.")

        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
            doc.save(tf.name)
            tmp_path = tf.name

        try:
            parser = DocxParser(tmp_path)
            dom = parser.parse()
            assert dom.document_metadata["title"] == "Core Property Title"
            assert dom.document_metadata["author"] == "Core Author"
            assert dom.document_metadata["keywords"] == "Core, Keywords"
            assert len(dom.front_matter.keywords) == 2
            assert "Core" in dom.front_matter.keywords
            assert "Keywords" in dom.front_matter.keywords
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)


class TestApiSelectionModeMetadataChecks:
    def test_selection_without_full_text_skips_doc_metadata(self):
        """When is_selection is True and full_text is omitted, missing metadata checks must not fire."""
        from rest_framework.test import APIClient
        client = APIClient()

        # Analyzing a single body paragraph
        payload = {
            "text": "This is a single body paragraph selected by the editor for copyediting.",
            "is_selection": True,
            "full_text": "",
            "target_language": "uk"
        }
        response = client.post("/analyze", data=payload, format="json")
        assert response.status_code == 200
        data = response.json()

        rule_ids = [item["rule_id"] for item in data]
        assert "MISSING_AFFILIATION" not in rule_ids
        assert "MISSING_ABSTRACT" not in rule_ids
        assert "MISSING_KEYWORDS" not in rule_ids

    def test_selection_with_full_text_evaluates_doc_metadata_once(self):
        """When is_selection is True and full_text is provided, document-level metadata checks evaluate on full_text."""
        from rest_framework.test import APIClient
        client = APIClient()

        # Selection is body paragraph, full_text is entire document missing abstract and affiliation
        payload = {
            "text": "This is a body paragraph in the middle of the paper.",
            "is_selection": True,
            "full_text": "A Sample Title\nAuthor Name\nKeywords: alpha, beta, gamma, delta, epsilon\nThis is body paragraph 1.\nThis is body paragraph 2.",
            "target_language": "uk"
        }
        response = client.post("/analyze", data=payload, format="json")
        assert response.status_code == 200
        data = response.json()

        # Affiliation: exactly 1 issue and 1 author query
        aff_issues = [item for item in data if item["rule_id"] == "MISSING_AFFILIATION"]
        assert len(aff_issues) == 1
        assert aff_issues[0]["para_index"] == -1
        assert aff_issues[0].get("is_document_level") is True

        aff_queries = [item for item in data if item["rule_id"] == "AUTHOR_QUERY" and "affiliation" in item["message"].lower()]
        assert len(aff_queries) == 1
        assert aff_queries[0]["para_index"] == -1
        assert aff_queries[0].get("is_document_level") is True

        # Abstract: exactly 1 issue and 1 author query
        abs_issues = [item for item in data if item["rule_id"] == "MISSING_ABSTRACT"]
        assert len(abs_issues) == 1
        assert abs_issues[0]["para_index"] == -1
        assert abs_issues[0].get("is_document_level") is True

        abs_queries = [item for item in data if item["rule_id"] == "AUTHOR_QUERY" and "abstract" in item["message"].lower()]
        assert len(abs_queries) == 1
        assert abs_queries[0]["para_index"] == -1
        assert abs_queries[0].get("is_document_level") is True

        # Keywords: present in full_text -> neither missing issue nor missing query
        kw_issues = [item for item in data if item["rule_id"] == "MISSING_KEYWORDS"]
        assert len(kw_issues) == 0

        kw_queries = [item for item in data if item["rule_id"] == "AUTHOR_QUERY" and "missing" in item["message"].lower() and "keyword" in item["message"].lower()]
        assert len(kw_queries) == 0

    def test_selection_with_full_metadata_in_full_text(self):
        """When full_text has all metadata, no document-level missing metadata is flagged."""
        from rest_framework.test import APIClient
        client = APIClient()

        full_doc = (
            "A Comprehensive Research Paper\n"
            "Dr. John Doe\n"
            "Department of Mathematics, Oxford University, Oxford, UK\n"
            "Abstract: This study presents an exhaustive investigation into numerical optimization with sufficient length and detail for the paper.\n"
            "Keywords: optimization, mathematics, algorithms\n"
            "Introduction: In this work we explore various aspects.\n"
        )
        payload = {
            "text": "Introduction: In this work we explore various aspects.",
            "is_selection": True,
            "full_text": full_doc,
            "target_language": "uk"
        }
        response = client.post("/analyze", data=payload, format="json")
        assert response.status_code == 200
        data = response.json()

        rule_ids = [item["rule_id"] for item in data]
        assert "MISSING_AFFILIATION" not in rule_ids
        assert "MISSING_ABSTRACT" not in rule_ids
        assert "MISSING_KEYWORDS" not in rule_ids
