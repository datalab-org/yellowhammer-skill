# Blocks

A block renders one kind of instrument data attached to an item. The registry is
**live-queryable**, so fetch it rather than trusting any list in a document:

```sh
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/info/blocks" \
  | jq -r '.data[] | "\(.id)\t\(.attributes.accepted_file_extensions // [] | join(" "))"'
```

The table below was generated from the demo instance and
is here for orientation only — the live registry is authoritative.

| blocktype | name | accepted extensions |
|---|---|---|
| `chat` | Whinchat assistant | - |
| `comment` | Comment | - |
| `cv` | Cyclic Voltammetry | `.mpr` `.txt` |
| `cycle` | Electrochemical cycling | `.mpr` `.txt` `.xls` `.xlsx` `.res` `.nda` `.ndax` `.csv` `.bdf` `.bdf.csv` `.bdf.parquet` `.bdf.gz` |
| `dsc` | DSC | `.txt` |
| `eis` | EIS | `.txt` `.mpr` `.pssession` |
| `ftir` | FTIR | `.asp` `.txt` |
| `gpc` | GPC/SEC | `.xlsx` `.xls` `.xlsx` `.xlsm` `.xlsb` `.odf` `.ods` `.odt` |
| `insitu-nmr` | NMR insitu | `.zip` |
| `insitu-uvvis` | UV-Vis insitu | `.zip` |
| `insitu-xrd` | XRD insitu | `.zip` |
| `media` | Media | `.png` `.jpeg` `.jpg` `.tif` `.tiff` `.mp4` `.mov` `.webm` `.pdf` `.svg` |
| `ms` | Mass spectrometry | `.asc` `.txt` |
| `nmr` | NMR | `.zip` `.jdx` `.dx` `.jdf` |
| `notsupported` | Not Supported | - |
| `raman` | Raman spectroscopy | `.txt` `.wdf` |
| `tabular` | Tabular Data Block | `.csv` `.txt` `.tsv` `.dat` `.xls` `.xlsx` `.xlsm` `.xlsb` `.odf` `.ods` `.odt` |
| `uv-vis` | UV-Vis | `.Raw8.txt` `.txt` |
| `xps` | XPS Block | `.VGD` `.vgd` |
| `xrd` | Powder XRD | `.xrdml` `.xy` `.dat` `.xye` `.rasx` `.cif` `.raw` `.brml` |

## Selecting the right files

Filter before you download. Two signals, and neither is sufficient alone:

- **accepted extensions** over-match — `.dat` and `.raw` are claimed by several types
- **block file references** under-match — a block's `file_id` is often `null` even when
  the item carries a parseable file

Take the union. In practice that picks the diffraction pattern off a sample and skips
the photograph attached beside it -- which matters, because the photo is often the
larger file.

```sh
EXTS=$(curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/info/blocks" \
  | jq -r '.data[] | select(.id=="xrd") | .attributes.accepted_file_extensions[]')
curl -sS -H "DATALAB-API-KEY: $DATALAB_API_KEY" "$API/get-item-data/$ID" \
  | jq -r --args '.item_data.files[]? | select(.name | endswith($ARGS.positional[])) | .name' $EXTS
```

## Local parsing vs datalab's parser

**Prefer local parsing.** Downloading the file and reading it yourself gives you the
numbers, costs no server work, and is a pure read.

You can parse columnar ASCII directly: `.dat`, `.xy`, `.xye`, `.csv`, and anything else
whose numeric rows can be read by skipping non-numeric lines. Pass `--x-col`/`--y-col`
when the layout is unusual.

**Binary formats cannot be parsed locally** — `.xrdml`, `.brml`, `.rasx`, Bruker NMR
project directories, `.mpr` from Biologic. For those, datalab's server-side parser is
the only option, which means creating or regenerating a block.

### Regenerating a block is a write

`POST /update-block` calls `_save_block_to_db()` — it persists to the database and
returns the generated plot payload, which can be megabytes of bokeh JSON. So:

- listing `blocks_obj` from `/get-item-data` — inventory only, safe
- creating or regenerating a block — goes through the write ritual in `writes.md`

If you do read generated output, extract the `ColumnDataSource` arrays from the bokeh
document and write those to a CSV and plot from that. Never let the whole document into
the conversation.
