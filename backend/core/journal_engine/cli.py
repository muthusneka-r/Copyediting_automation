import typer
from journal_engine.parser import DocxParser
from journal_engine.classifier import StructureClassifier
from journal_engine.metadata import MetadataValidator
from journal_engine.headings import HeadingDetector
from journal_engine.rules import RuleEngine
from journal_engine.scientific import ScientificValidator
from journal_engine.references import ReferenceValidator
from journal_engine.queries import QueryGenerator
from journal_engine.report import ReportGenerator

app = typer.Typer()

@app.command()
def process(file_path: str, config_path: str, output_report: str = "report.json"):
    typer.echo(f"Processing {file_path} with config {config_path}...")
    
    # 1. Parse
    parser = DocxParser(file_path)
    dom = parser.parse()
    typer.echo("Parsing complete.")
    
    # 2. Structure Classification
    classifier = StructureClassifier()
    dom = classifier.classify(dom)
    typer.echo("Structure classification complete.")
    
    # 3. Metadata Validation
    meta_val = MetadataValidator()
    dom.front_matter, meta_errors = meta_val.validate(dom.front_matter)
    
    # 4. Heading Detection
    heading_det = HeadingDetector()
    heading_det.detect_headings(dom)
    
    # 5. Rule Engine
    engine = RuleEngine(config_path)
    results = engine.validate_document(dom)
    
    # 6. Advanced Validators
    sci_val = ScientificValidator()
    sci_errors = sci_val.validate(dom)
    
    ref_val = ReferenceValidator()
    ref_errors = ref_val.validate(dom)
    
    # 7. Query Generation (aggregate queries based on errors)
    queries = []
    q_gen = QueryGenerator()
    if not dom.front_matter.abstract:
        queries.append(q_gen.generate_query("missing_abstract"))
    # ... append other queries ...
    
    # 8. Report Generation
    reporter = ReportGenerator()
    report = reporter.generate_json_report(results, queries, output_report)
    typer.echo(f"Processing finished. Report saved to {output_report}")

if __name__ == "__main__":
    app()
