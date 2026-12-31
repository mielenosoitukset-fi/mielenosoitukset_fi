"""One bounded PDFium process per incoming PDF. Never execute document actions."""
import resource
import sys


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    import pypdfium2 as pdfium

    with pdfium.PdfDocument(sys.stdin.buffer.read()) as doc:
        page = doc[0]
        scale = min(2, 1200 / max(page.get_size()))
        bitmap = page.render(scale=scale)
        bitmap.to_pil().save(sys.stdout.buffer, format="PNG")


if __name__ == "__main__":
    main()
