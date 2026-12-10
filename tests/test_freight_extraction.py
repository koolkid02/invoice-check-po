
from pathlib import Path

from app.extract import read_pdf_pages
from app.freight.key_value_extractor import extract_key_value_pairs
from app.freight.normalizer import normalize_observations
# Replace this with the path to your actual invoice PDF
pdf_path = Path("01_accept_meridian.pdf")

pages, error = read_pdf_pages(pdf_path, max_pages=20)

if error:
    print("PDF error:", error)
else:
    observations = extract_key_value_pairs(pages)

    print(f"Pages read: {len(pages)}")
    print(f"Observations found: {len(observations)}")

    for item in observations:
        print(item)


normalized = normalize_observations(observations)

print("\nNORMALIZED FIELDS")

for field, value in normalized["fields"].items():
    print(f"{field}: {value} ({type(value).__name__})")

print("\nNORMALIZATION ERRORS")
print(normalized["errors"])
