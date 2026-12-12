# RisForge

**RisForge** is an open-source cross-platform desktop application and Python library for managing bibliographic references and systematic-review citation workflows.

It is designed for researchers who need to combine exports from multiple databases, deduplicate records without losing metadata, convert citation formats, and enrich incomplete references with scholarly metadata and open-access links.

## Quick Start

### Windows (Standalone)

A standalone Windows installer is available for users who do not want to install Python.

Download the latest release from the [GitHub Releases](https://github.com/amyrhexa/risforge/releases) page and run the `Risforge-*-Windows-x64.exe` installer.

### Python (`uv`)

RisForge supports **Python 3.10+** and is available on PyPI.

**Run the desktop app immediately without manual installation:**

```bash
uvx risforge
```

**Install globally as a CLI/desktop tool:**

```bash
uv tool install risforge
risforge
```

**Add to an existing `uv` project (for library usage):**

```bash
uv add risforge
```

_(Alternatively, install into an active virtual environment with `uv pip install risforge`.)_

## Features

### Citation Conversion

Convert several common citation-export formats into structured RIS records:

- PubMed exports: `.nbib`, `.medline`, `.pubmed`
- Plain-text bibliographies: `.txt`
- APA, Vancouver, and numbered reference styles

### Multi-Database Merging

Combine citation exports from sources such as:

- Scopus
- Web of Science
- PubMed
- Reference managers
- Other RIS-compatible sources

Records are consolidated into a single workflow without modifying the original input files.

### Non-Destructive Deduplication

RisForge identifies duplicate records using bibliographic identifiers and normalized metadata, including:

- Exact DOI matches
- Normalized title + first-author matching

When duplicates are found, RisForge retains the most complete record as the base and merges missing metadata from the other records.

List-valued fields such as authors and keywords are combined rather than discarded.

### Metadata Enrichment

RisForge can retrieve missing bibliographic metadata from:

- [Crossref](https://www.crossref.org/)
- [OpenAlex](https://openalex.org/)
- [Semantic Scholar](https://www.semanticscholar.org/)
- [Unpaywall](https://unpaywall.org/)

Depending on the available source data, enrichment can provide missing:

- Abstracts
- Journal information
- Keywords
- DOIs and identifiers
- Open-access PDF links

Existing metadata is preserved rather than blindly overwritten.

### Excel Export

Turn any RIS result into a tidy `.xlsx` table: **Article ID**, **Title**, **First Author**, **Year**, **Journal**, plus all authors, type, volume, issue, pages, DOI, link, keywords and abstract. Headers are colour-grouped, rows are banded, and DOIs are clickable.

### Safe File Handling

RisForge treats source files as read-only during processing.

Generated files are written to the selected output directory, with output handling designed to minimise the risk of leaving partially written result files.

## Desktop Application

The desktop interface brings the complete citation workflow into a single application.

![RisForge desktop workflow](risforge/resources/screenshot.png)

### 1. Add input files

Add sources using:

- **Add Files…**
- **Add Folder...**
- Drag and drop

Folder imports can be scanned recursively.

### 2. Select operations

Choose the operations required for the workflow:

**Combine files into one**

Combines records from all selected inputs into a unified dataset.

**Remove duplicates**

Identifies duplicate references and merges their metadata while preserving useful information.

**Fill in missing details**

Queries supported scholarly services to fill selected missing metadata fields.

**Export to Excel**

Creates an `.xlsx` table from the final RIS result of each run.

An email address is required for services that use it for polite API access.

### 3. Select the output directory

Choose where generated files should be written.

The default output directory is:

```text
~/risforge-output
```

### 4. Run the workflow

Click **Run Workflow** to start processing.

During execution, the application provides:

- Progress information
- A collapsible activity log
- A **Stop** control for interrupting the workflow

### 5. Inspect the results

After completion, the results area provides access to the generated outputs, including:

- The primary RIS output
- The output directory
- JSON execution reports

## Python API

RisForge can also be used as a Python library for reproducible scripts and data-processing pipelines.

### Complete workflow

```python
from pathlib import Path

from risforge import WorkflowConfig, run_workflow

config = WorkflowConfig(
    input_paths=[
        Path("scopus.ris"),
        Path("pubmed.nbib"),
    ],
    output_dir=Path("./output"),
    merge=True,
    clean=True,
    enrich=True,
    email="researcher@example.edu",
    export_excel=True,
)

result = run_workflow(config)

print(f"Cleaned records: {result.records_cleaned}")
print(f"Enriched records: {result.records_enriched}")
print(f"Primary output: {result.primary_output_file}")
```

### Individual operations

Deduplicate an existing RIS file:

```python
from risforge import clean_ris_file

records, errors = clean_ris_file(
    "raw.ris",
    "cleaned.ris",
)
```

Export a RIS file to Excel:

```python
from risforge import export_ris_to_xlsx

export_ris_to_xlsx("cleaned.ris", "articles.xlsx")
```

Convert citations to RIS:

```python
from risforge import convert_to_ris

convert_to_ris(
    ["citations.txt", "export.nbib"],
    "converted.ris",
)
```

## Development

Clone the repository and sync the environment (requires [uv](https://docs.astral.sh/uv/)):

```bash
git clone https://github.com/amyrhexa/risforge.git
cd risforge
uv sync --all-extras
```

Run the desktop application from source:

```bash
uv run risforge
```

Run the test suite:

```bash
uv run pytest -v
```

Run static checks:

```bash
uv run ruff check .
uv run black --check .
```

## License

RisForge is open-source software released under the [MIT License](https://www.google.com/search?q=LICENSE).

```

```
