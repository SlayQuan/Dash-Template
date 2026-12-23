# Internal county CHA builder

This folder holds per-county build manifests for Dayquan and Adolfo. The
builder is local-only. It is not published with the Quarto site.

## Workflow

1. Start the local UI from the repo root:

```bash
python3 scripts/county_builder.py serve --from-live
```

2. Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/).
3. Pick a New York county, turn chapters / Leading Health Issues
   sub-chapters / indicators on or off, and set branding.
4. Save the manifest to `client-builds/<slug>.yml`.
5. Build a single-county bundle into `builds/<slug>/`.

The same steps work from the command line:

```bash
python3 scripts/county_builder.py init --place orange-county --out client-builds/orange-county.yml --from-live
python3 scripts/county_builder.py build --config client-builds/orange-county.yml --out builds/orange-county --from-live
```

`--from-live` reads the published GitHub Pages place files when
`assets/places/` is not on this machine. `--payload path/to/orange-county.json`
uses a local file instead.

## Manifest fields

See `orange-county.example.yml`.

| Field | Meaning |
|---|---|
| `place_slug` | Place file slug, for example `orange-county`. |
| `county_name` | Display name, for example `Orange County`. |
| `department_name` | Health department name used in branding. |
| `hosted_url` | Client site URL, for example `https://orange-county.thruline.io`. |
| `theme.primary_color` | Brand primary hex color. |
| `theme.accent_color` | Brand accent hex color. |
| `theme.logo_path` | Relative logo path. |
| `include_chapters` | Enabled chapter slugs: `demographics`, `mortality`, `social-determinants`, `leading-health-issues`, `health-behaviors`, plus optional narrative pages. |
| `include_lhi_subchapters` | Enabled Leading Health Issues sub-chapter slugs from `scripts/lhi_structure.py`. |
| `exclude_indicators` | Indicator IDs or exact indicator titles to leave out. |
| `include_narratives` | Default `true`. When true, matching `data/narratives/<place>/<chapter>.json` files are copied and filtered to included indicators. |

## Bundle contents

`builds/<slug>/` contains:

- `county-config.yml` branded for the client, with `site.public_place_picker: false` and `site.single_county_slug`
- `assets/places/<slug>.json` filtered payload
- `assets/places/index.json` with only this county
- `data/narratives/<slug>/<chapter>.json` when narratives exist
- `build-summary.json` with included vs excluded counts

A published single-county `index.json` makes the home page open that
county's dashboard directly. The public county picker stays off.
