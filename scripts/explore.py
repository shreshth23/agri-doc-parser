from pathlib import Path
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.datamodel.base_models import InputFormat

pdfs = [
    Path("data/2025_dec.pdf"),
    # Path("data/2026_jan.pdf"),
]

output_dir = Path("output")
output_dir.mkdir(exist_ok=True)

pipeline_options = PdfPipelineOptions()
pipeline_options.do_ocr = False
pipeline_options.do_table_structure = True
pipeline_options.images_scale = 0.5

converter = DocumentConverter(
    format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
)

BATCH_SIZE = 5  # pages per batch — keep small to avoid bad_alloc

for pdf in pdfs:
    if not pdf.exists():
        print(f"not found: {pdf}")
        continue

    print(f"processing {pdf.name}...")

    all_md = []
    table_idx = 0
    MAX_PAGES = 10000  # docling stops naturally at actual last page

    for start in range(1, MAX_PAGES + 1, BATCH_SIZE):
        end = start + BATCH_SIZE - 1
        print(f"  batch pages {start}-{end}...", end=" ", flush=True)

        try:
            result = converter.convert(str(pdf), page_range=(start, end))
            doc = result.document

            md = doc.export_to_markdown()
            if not md.strip():
                print("end of document")
                break
            all_md.append(md)

            for table in doc.tables:
                df = table.export_to_dataframe(doc)
                csv_out = output_dir / f"{pdf.stem}_table_{table_idx}.csv"
                df.to_csv(csv_out, index=False)
                table_idx += 1

            print(f"ok ({len(md):,} chars, {len(doc.tables)} tables)")

        except Exception as e:
            print(f"failed: {e}")
            break  # past end of PDF, stop

    full_md = "\n\n".join(all_md)
    out_file = output_dir / f"{pdf.stem}.md"
    out_file.write_text(full_md, encoding="utf-8")
    print(f"\n  done — {len(full_md):,} total chars, {table_idx} tables -> {out_file}")
