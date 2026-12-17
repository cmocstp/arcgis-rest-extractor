# ArcGIS REST Services Extractor

A Python script for extracting data from ArcGIS REST services into a local file geodatabase using ArcGIS Pro.

![Python Version](https://img.shields.io/badge/python-3.x-blue.svg)
![ArcGIS Pro](https://img.shields.io/badge/ArcGIS%20Pro-3.3-green.svg)
![License](https://img.shields.io/badge/license-MIT-blue.svg)

Based on Christopher Pickett's [arcgis-rest-extractor](https://github.com/cpickett101/arcgis-rest-extractor) (2025). This fork adds support for native coordinate systems, FeatureServer endpoints, and changes to extraction settings during an active session.

## Features

- Extract all available feature layers or select individual layers by ID.
- Support ArcGIS REST MapServer and FeatureServer endpoints.
- Display available layers and prompt for corrections to invalid layer IDs.
- Use the native coordinate reference system (CRS) of each layer by default.
- Verify spatial references during retrieval and after conversion to a feature class.
- Apply a SQL WHERE clause and configure the batch size.
- Create a file geodatabase if one does not already exist.
- Skip existing feature classes or generate unique names to avoid overwriting them.
- Change the service URL, output location, layer selection, SQL filter, and batch size without restarting the script.
- Report successful, failed, empty, and skipped layers at the end of extraction.

## Requirements

- ArcGIS Pro 3.3+ with access to its Python environment.
- `arcpy` and `requests`.
- Network access to an ArcGIS REST service that permits feature queries.
- Write access to the output directory and sufficient temporary disk space.

The remaining imports are part of the Python standard library. No additional third-party packages are required beyond those used by the original script.

## Usage

Download or clone the repository. The extractor consists of a single Python script and does not require a separate configuration file!

### ArcGIS Pro Notebook

Open a notebook in ArcGIS Pro and run the script from a cell:

```python
%run "C:/GIS/Scripts/arcgis-rest-extractor.py"
```

Replace the path with the location of the script.

### ArcGIS Pro Python Command Prompt

Navigate to the directory containing the script and run:

```cmd
python arcgis-rest-extractor.py
```

Use the ArcGIS Pro Python environment rather than a standalone Python installation without ArcPy.

## Extraction Settings

When the script starts, provide the following:

1. **Service URL:** The full URL of a MapServer or FeatureServer service. Do not include an individual layer ID or a query operation.
2. **Output geodatabase:** The path to an existing or new `.gdb`.
3. **Layer selection:** Choose all available layers or enter one or more IDs from the displayed list (e.g. `0,2,5`).
4. **SQL WHERE clause:** Enter a filter or accept `1=1` to extract all records.
5. **Batch size:** Enter the maximum number of features to request at a time. The script reduces this value to the service's record limit where applicable.
6. **Existing feature classes:** Choose `skip` or `unique`.

Review the configuration summary before proceeding with extraction.

After the run, enter `yes` at the prompt to change settings or perform another extraction. Press Enter to retain a previous value. Changing the service URL resets the layer selection.

### Example

```text
Service URL: https://server/arcgis/rest/services/Sewers/MapServer
Output GDB: C:\GIS_Data\Sewers.gdb
Layer IDs: 0,2
SQL WHERE clause: 1=1
Batch size: 1000
Existing feature classes: unique
```

### Default Settings

The defaults can also be changed near the beginning of the Python script.

| Setting | Default | Description |
| --- | --- | --- |
| `BATCH_SIZE` | `1000` | Maximum features per request, subject to the service limit. |
| `REQUEST_TIMEOUT` | `(15, 120)` | Connection and read timeouts in seconds. |
| `MAX_ATTEMPTS` | `3` | Maximum request attempts, including the initial attempt. |
| `OUTPUT_WKID` | `None` | Use the native CRS. Set a WKID to request a specific output CRS. |
| `WHERE_CLAUSE` | `"1=1"` | SQL filter applied when requesting object IDs. |
| `EXISTING_OUTPUT` | `"unique"` | Generate a unique name or skip existing outputs. |

The SQL filter applies to every selected layer. Use separate runs if layers require different fields or filters.

With `skip`, the script checks the feature class name, not the contents of the existing dataset. With `unique`, ArcPy generates a new name. Neither option is intended to overwrite existing data.

## Coordinate Systems

By default, `OUTPUT_WKID = None`.

The script first checks the layer's source spatial reference. If that information is unavailable, it uses the published layer or extent spatial reference. When no CRS is advertised, it uses the spatial reference returned by the service and checks subsequent responses against it.

If a published WKID is available and its definition matches the source CRS, the script uses the published representation. Otherwise, it retains the source definition.

CRS verification compares the coordinate system definitions, including horizontal and applicable vertical references. It allows differences in the outer WKT name and geodatabase storage settings when the definitions otherwise match. A CRS mismatch that cannot be resolved stops extraction of that layer and reports the relevant spatial reference information. The extractor is designed to handle this distinction without a hardcoded WKID.

To request a specific output coordinate system, edit the following setting:

```python
OUTPUT_WKID = WKID_ID_HERE
```
Use a WKID appropriate to your data, or leave the setting as `None` for automatic selection.

Please note that CRS verification does **not** establish accuracy. Verify all geometry coordinates against the source, or guarantee that source geodatabase precision settings are retained.

## How It Works

1. Retrieve service and layer metadata.
2. Request the object IDs matching the SQL filter.
3. Download geometry and attributes in batches, checking each response against the requested IDs. Split incomplete batches into smaller requests as needed.
4. Write the resulting Esri JSON to a temporary file rather than assembling all features in memory.
5. Convert the JSON to a temporary feature class using ArcPy.
6. Verify feature counts and CRS before renaming the temporary feature class to its final name.
7. Remove temporary files and summarize the extraction results.

The captured object IDs provide a basis for checking completeness. An editable service can change during extraction, so the result is not a transactional snapshot.

## Troubleshooting

| Issue | Suggested action |
| --- | --- |
| Service URL is invalid | Confirm that the URL ends in `/MapServer` or `/FeatureServer` and is accessible. |
| Invalid layer IDs | Select IDs from the displayed list. |
| Invalid SQL expression | Check the layer's field names and supported SQL syntax, or reset the filter to `1=1`. |
| Request timeout | Reduce the batch size or increase `REQUEST_TIMEOUT`. |
| Output geodatabase or schema lock error | Check write permissions, close applications holding locks, or select another output location. |
| CRS mismatch | Inspect the reported WKIDs and WKT. Confirm the source and output definitions before setting an explicit WKID. |
| Failed layer | Start another extraction, select the failed layer ID(s) from the summary, and adjust the relevant settings. |

## Limitations

- Intended for public or otherwise directly accessible, queryable spatial feature layers. Token generation and authenticated session management are not implemented.
- Group layers and non-feature layers identified in service metadata are excluded. Standalone tables, attachments, related records, source symbology, domains, and subtypes are not purpose-built export targets.
- Empty query results do not create an output feature class.
- A failed layer must be extracted again from the beginning. Downloads do not resume from a previous batch.
- The script has been checked through Python syntax validation and simulated REST and ArcPy tests. Validate the output in your ArcGIS Pro environment before relying on it for production work.

## License and Attribution

MIT License. See the original repository for the license.

- Original author: Christopher Pickett (October 20, 2025).
- Fork: CMO, City of Saint Paul, MN.
- Original repository: https://github.com/cpickett101/arcgis-rest-extractor

<p align="center">
  <img src="(images/Logo_for_Saint_Paul,_MN.png)" alt="Alt text" width="300" height="200">
</p>

