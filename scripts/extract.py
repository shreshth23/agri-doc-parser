from pathlib import Path
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.datamodel.base_models import InputFormat

BATCH_SIZE = 5


def get_converter():
    pipeline_options = PdfPipelineOptions()
    pipeline_options.do_ocr = False
    pipeline_options.do_table_structure = True
    pipeline_options.images_scale = 0.25  # lower = faster on image-heavy PDFs

    # Force CPU to avoid CUDA init errors on servers with outdated GPU drivers.
    # AcceleratorOptions was added in docling v2 — skip gracefully on older builds.
    try:
        from docling.datamodel.pipeline_options import AcceleratorOptions, AcceleratorDevice
        pipeline_options.accelerator_options = AcceleratorOptions(
            num_threads=4, device=AcceleratorDevice.CPU
        )
    except ImportError:
        pass

    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)}
    )


def extract(pdf_path: Path, output_dir: Path, converter, stem: str = None) -> Path:
    all_md = []
    out_name = stem if stem else pdf_path.stem

    for start in range(1, 10001, BATCH_SIZE):
        end = start + BATCH_SIZE - 1
        print(f"  batch pages {start}-{end}...", end=" ", flush=True)
        try:
            result = converter.convert(str(pdf_path), page_range=(start, end))
            doc = result.document
            md = doc.export_to_markdown()
            if not md.strip():
                print("end of document")
                break
            all_md.append(md)
            print(f"ok ({len(md):,} chars)")

        except Exception as e:
            if all_md:
                print("end of document")
            else:
                print(f"ERROR: {e}")
            break

    full_md = "\n\n".join(all_md)
    out = output_dir / f"{out_name}.md"
    out.write_text(full_md, encoding="utf-8")
    print(f"  extracted {len(full_md):,} chars -> {out.name}")
    return out
