"""
ArcGIS REST Services Extractor

Based on Christopher Pickett's arcgis-rest-extractor (2025): https://github.com/cpickett101/arcgis-rest-extractor
Modified to support native coordinate systems and changes to extraction settings during an active session, with a couple of QoL additions thrown in as well.

CMO - City of St. Paul (2026)

"""

"""
Goals
1. native crs support and crs verification
2. FeatureServer support
3. Display available layers
4. prompt user for any invalid layer id correction
5. Implement in-session change of service URLs and output directories
6. Configurable SQL filtering, batch size
7. Allow user to skip or use unique names for feature classes..?
"""

import arcpy
import requests
import json
import os
import tempfile
import time
import re
# from urllib.parse import urlsplit, urlunsplit
# DONT NEED 'EM

# Default settings
BATCH_SIZE = 1000
REQUEST_TIMEOUT = (15, 120) # Connect and read (in seconds)
MAX_ATTEMPTS = 3
OUTPUT_WKID = None # Having this set to None means the script will depend on the native CRS of a layer or collection of layers. Set a WKID here to reproject to something else automatically
WHERE_CLAUSE = "1=1"
EXISTING_OUTPUT = "unique" # Unique or skip

def get_user_inputs(service_url="", output_gdb="", layer_ids=None,
                    where=WHERE_CLAUSE, batch_size=BATCH_SIZE,
                    existing=EXISTING_OUTPUT):
    """
    Get user inputs for service URL and output location
    """
    # Get service url
    print("\nEnter the ArcGIS REST MapServer or FeatureServer URL:")
    print("Example: https://server/arcgis/rest/services/Folder/ServiceName/MapServer")
    previous_url = service_url
    while True:
        service_url = (input(f"Service URL [{service_url}]: ").strip() or service_url)
        service_url = service_url.split('?', 1)[0].rstrip('/')
        service_info = verify_service_url(service_url)
        if service_info is not None:
            break
    if service_url != previous_url:
        layer_ids = None

    # Get output geodatabase path
    print("\nEnter the output file geodatabase path:")
    print("Example: C:\\GIS_Data\\MyData.gdb")
    while True:
        path = input(f"Output GDB [{output_gdb}]: ").strip() or output_gdb
        # Remove quotes if user copied path with quotes
        path = path.strip('"').strip("'").strip()
        if path and os.path.normpath(path).lower().endswith('.gdb'):
            output_gdb = os.path.abspath(path)
            if not os.path.exists(output_gdb) or arcpy.Exists(output_gdb):
                break
        print("Enter a valid file geodatabase path ending in .gdb.")

    # Display available layers
    layers = get_layers(service_info)
    valid_ids = {layer['id'] for layer in layers}
    print("\nAvailable layers:")
    for layer in layers:
        print(f"  {layer['id']}: {layer['name']}")

    # Ask if user wants to extract all layers or specific ones
    print("\nDo you want to extract:")
    print("1. All layers")
    print("2. Specific layer(s) by ID")
    default = '2' if layer_ids is not None else '1'
    while True:
        choice = input(f"Enter choice (1 or 2) [{default}]: ").strip() or default
        if choice == '1':
            layer_ids = None
            break
        if choice == '2':
            print("\nEnter layer ID(s) to extract (comma-separated):")
            print("Example: 0,5,10 or just 22")
            previous = ','.join(map(str, layer_ids or []))
            while True:
                layer_input = input(f"Layer ID(s) [{previous}]: ").strip() or previous
                try:
                    selected = list(dict.fromkeys(int(x.strip()) for x in layer_input.split(',')))
                    invalid = set(selected) - valid_ids
                    if invalid:
                        print(f"Invalid layer IDs: {', '.join(map(str, sorted(invalid)))}")
                        continue
                    layer_ids = selected
                    break
                except ValueError:
                    print("Invalid layer IDs. Enter integers separated by commas.")
            break
        print("Enter 1 or 2.")

    where = input(f"SQL WHERE clause [{where}]: ").strip() or where # Finally
    while True:
        value = input(f"Batch size [{batch_size}]: ").strip()
        try:
            size = int(value) if value else batch_size
            if size > 0:
                batch_size = size
                break
        except ValueError:
            pass
        print("Enter a positive integer.")
    while True:
        choice = input(f"Existing feature classes (skip/unique) [{existing}]: ").strip().lower() or existing
        if choice in ('skip', 'unique'):
            existing = choice
            break
        print("Enter skip or unique.")
    return service_url, output_gdb, layer_ids, where, batch_size, existing, service_info


def get_layers(service_info):
    """Exclude group layers and non-feature layers listed by the service."""
    return [layer for layer in service_info.get('layers', [])
            if not layer.get('subLayerIds') and layer.get('type') in (None, 'Feature Layer')]


def verify_service_url(service_url):
    """
    Verify that the service URL is accessible
    """
    try:
        if not service_url.startswith(('http://', 'https://')) or not service_url.lower().endswith(('/mapserver', '/featureserver')):
            raise ValueError('Enter a MapServer or FeatureServer service URL (without a layer ID).')
        print(f"\nVerifying service URL: {service_url}")
        service_info = request_json(requests, service_url, {'f': 'json'})
        if not get_layers(service_info):
            raise ValueError('No feature layers found in this service.')
        print(f"✓ Service accessible: {service_info.get('mapName') or service_url.split('/')[-2]}")
        return service_info
    except Exception as e:
        print(f"✗ Error verifying service: {e}")
        return None


def request_json(session, url, params=None, post=False):
    """Read ArcGIS JSON, retrying transient network/server failures..."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            if post:
                response = session.post(url, data=params, timeout=REQUEST_TIMEOUT)
            else:
                response = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            data = response.json()
            if 'error' in data:
                error = data['error']
                message = "{}: {} {}".format(
                    error.get('code', ''), error.get('message', 'ArcGIS error'),
                    '. '.join(error.get('details') or []))
                if error.get('code') in (429, 500, 502, 503, 504):
                    raise requests.exceptions.RequestException(message)
                raise RuntimeError(message)
            return data
        except (requests.exceptions.RequestException, ValueError) as exc:
            if attempt == MAX_ATTEMPTS - 1:
                raise
            print(f"  Request failed. Retrying ({attempt + 2}/{MAX_ATTEMPTS}): {exc}")
            time.sleep(2 ** attempt)


def spatial_reference(sr):
    """Convert REST spatial reference JSON to an ArcPy spatial reference."""
    if sr.get('wkt2') or sr.get('wkt'):
        result = arcpy.SpatialReference(text=sr.get('wkt2') or sr['wkt'])
    elif sr.get('latestWkid') or sr.get('wkid'):
        wkid = sr.get('latestWkid') or sr['wkid']
        vcs = sr.get('latestVcsWkid') or sr.get('vcsWkid')
        result = arcpy.SpatialReference(wkid, vcs) if vcs else arcpy.SpatialReference(wkid)
    else:
        raise RuntimeError('No usable spatial reference returned by the service.')
    if result.name == 'Unknown':
        raise RuntimeError('Unknown spatial reference.')
    return result


def crs_definition(sr):
    """Return WKT without storage settings or the CRS display name."""
    wkt = sr.exportToString().split(';', 1)[0].strip()
    # The outer name may differ even when the datum and projection are identical.
    return re.sub(r'^([A-Z][A-Z0-9_]*\s*\[\s*)"(?:""|[^"])*"',
                  r'\1"CRS"', wkt, count=1, flags=re.IGNORECASE)


def same_crs(a, b):
    """Compare CRS definitions without geodatabase precision settings."""
    if a.name == 'Unknown' or b.name == 'Unknown':
        return False
    if a == b:
        return True

    # ArcPy appends storage parameters after the WKT definition.
    a_wkt = a.exportToString().split(';', 1)[0].strip()
    b_wkt = b.exportToString().split(';', 1)[0].strip()
    if a_wkt == b_wkt and a_wkt:
        return True
    if a_wkt and b_wkt and crs_definition(a) == crs_definition(b):
        return True

    # A matching registered WKID is sufficient if the vertical CRS also matches(?)
    if a.factoryCode > 0 and a.factoryCode == b.factoryCode:
        av, bv = a.VCS, b.VCS
        if av is None and bv is None:
            return True
        if av is not None and bv is not None:
            if av.factoryCode > 0 and av.factoryCode == bv.factoryCode:
                return True

    # Let Arcpy compare the definitions with default precision settings
    return (arcpy.SpatialReference(text=a_wkt)
            == arcpy.SpatialReference(text=b_wkt))


def crs_label(sr):
    """Include horizontal and vertical WKIDs in mismatch messages."""
    vcs = sr.VCS
    vertical = f"{vcs.name} (WKID: {vcs.factoryCode})" if vcs is not None else "None"
    return f"{sr.name} (WKID: {sr.factoryCode}, VCS: {vertical})"


def fetch_feature_batches(session, query_url, object_ids, oid_field, out_sr=None):
    """Yield complete batches. Split truncated responses instead of losing rows."""
    params = {
        'objectIds': ','.join(map(str, object_ids)),
        'outFields': '*', 'returnGeometry': 'true',
        'returnZ': 'true', 'returnM': 'true',
        'f': 'json'
    }
    if out_sr:
        params['outSR'] = json.dumps(out_sr)
    data = request_json(session, query_url, params, post=True)
    features = data.get('features')
    if not isinstance(features, list):
        raise RuntimeError('Query response did not contain a feature list!')
    returned_ids = [feature.get('attributes', {}).get(oid_field)
                    for feature in features]
    expected = set(object_ids)
    if any(oid not in expected for oid in returned_ids):
        raise RuntimeError('Server returned missing or unexpected object IDs.')
    if len(returned_ids) != len(set(returned_ids)):
        raise RuntimeError('Server returned duplicate object IDs.')
    if set(returned_ids) != expected:
        if len(object_ids) == 1:
            raise RuntimeError(
                f'Feature {object_ids[0]} was not returned. The source may have '
                'changed during extraction. Rerun to obtain a complete export.')
        midpoint = len(object_ids) // 2
        # Discarding incomplete response... retrying both smaller groups.
        yield from fetch_feature_batches(
            session, query_url, object_ids[:midpoint], oid_field, out_sr)
        yield from fetch_feature_batches(
            session, query_url, object_ids[midpoint:], oid_field, out_sr)
        return
    yield data


def extract_layer_data(service_url, layer_id, output_fc, where=WHERE_CLAUSE, batch_size=BATCH_SIZE):
    """Download every ID in a layer, then convert one complete Esri JSON file.
    IDs are captured at the start. Geometry batches are streamed to disk rather
    than retained in memory. A changing source is not a transactional snapshot.
    No final output is written until every captured ID has been downloaded.
    """
    layer_url = f"{service_url}/{layer_id}"
    temp_json = None
    staging_fc = None
    try:
        with requests.Session() as session:
            layer_info = request_json(session, layer_url, {'f': 'json'})
            geometry_type = layer_info.get('geometryType')
            if not geometry_type:
                print(f"  Skipping layer {layer_id}: not a spatial feature layer.")
                return False
            # Prefer the source CRS over the published map CRS
            source_sr = (layer_info.get('sourceSpatialReference') or layer_info.get('spatialReference')
                         or (layer_info.get('extent') or {}).get('spatialReference'))
            out_sr = {'wkid': OUTPUT_WKID} if OUTPUT_WKID else source_sr
            expected_sr = spatial_reference(out_sr) if out_sr else None
            # Use the published WKID only if it matches the native CRS.
            published_sr = (layer_info.get('spatialReference')
                            or (layer_info.get('extent') or {}).get('spatialReference'))
            if (OUTPUT_WKID is None and expected_sr is not None and published_sr
                    and (published_sr.get('latestWkid') or published_sr.get('wkid'))):
                try:
                    published = spatial_reference(published_sr)
                except Exception:
                    published = None
                if published is not None and same_crs(expected_sr, published):
                    out_sr = published_sr
                    expected_sr = published
            if expected_sr is not None:
                print(f"  Requested CRS: {crs_label(expected_sr)}")
            if not OUTPUT_WKID and not layer_info.get('sourceSpatialReference'):
                print("  Source CRS not advertised. Using the published layer or service CRS.")
            query_url = f"{layer_url}/query"
            print(f"  Retrieving object IDs for layer {layer_id}...")
            id_data = request_json(session, query_url, {
                'where': where, 'returnIdsOnly': 'true', 'f': 'json'
            }, post=True)
            if not isinstance(id_data.get('objectIds'), list):
                raise RuntimeError('Service did not return an object ID list.')
            if id_data.get('exceededTransferLimit'):
                raise RuntimeError('Service truncated the object ID list. Cannot verify completeness.')
            object_ids = sorted(set(id_data['objectIds']))
            total = len(object_ids)
            oid_field = (id_data.get('objectIdFieldName')
                         or layer_info.get('objectIdField')
                         or next((field['name'] for field in layer_info.get('fields', [])
                                  if field.get('type') == 'esriFieldTypeOID'), None))
            if not oid_field:
                raise RuntimeError('Cannot identify the object ID field.')
            if total == 0:
                print(f"  No features found in layer {layer_id}.")
                return None
            service_limit = int(layer_info.get('maxRecordCount') or batch_size)
            batch_size = max(1, min(batch_size, service_limit))
            print(f"  Found {total:,} features. Downloading up to {batch_size:,} per request.")
            completed = 0
            with tempfile.NamedTemporaryFile(
                    mode='w', encoding='utf-8', suffix='.json',
                    prefix=f'rest_layer_{layer_id}_',
                    dir=arcpy.env.scratchFolder, delete=False) as stream:
                temp_json = stream.name
                for start in range(0, total, batch_size):
                    for data in fetch_feature_batches(
                            session, query_url,
                            object_ids[start:start + batch_size], oid_field, out_sr):
                        response_sr = spatial_reference(data.get('spatialReference') or {})
                        if expected_sr is None:
                            expected_sr = response_sr
                        if not same_crs(response_sr, expected_sr):
                            raise RuntimeError(f'CRS mismatch: expected {crs_label(expected_sr)}, got {crs_label(response_sr)}.')
                        if completed == 0:
                            header = {key: value for key, value in data.items()
                                      if key not in ('features', 'exceededTransferLimit')}
                            header.setdefault('geometryType', geometry_type)
                            header.setdefault('fields', layer_info['fields'])
                            stream.write(json.dumps(header, ensure_ascii=False)[:-1])
                            stream.write(', "features": [')
                        for feature in data['features']:
                            if completed:
                                stream.write(',')
                            json.dump(feature, stream, ensure_ascii=False)
                            completed += 1
                        print(f"  Downloaded {completed:,} / {total:,} features ({completed / total:.1%})")
                stream.write(']}')
            if completed != total:
                raise RuntimeError(f'Download count mismatch: {completed:,} / {total:,}.')
        # Stage conversion so a failed/incomplete conversion cannot replace output.
        staging_fc = arcpy.CreateUniqueName('rest_extract_stage', os.path.dirname(output_fc))
        print('  Converting complete download to a feature class...')
        with arcpy.EnvManager(outputCoordinateSystem=None, extent=None, overwriteOutput=False):
            arcpy.conversion.JSONToFeatures(temp_json, staging_fc)
            count = int(arcpy.management.GetCount(staging_fc)[0])
            if count != total:
                raise RuntimeError(f'Output count mismatch: {count:,} / {total:,}.')
            actual_sr = arcpy.Describe(staging_fc).spatialReference
            if not same_crs(actual_sr, expected_sr):
                print(f"  Expected CRS WKT: {expected_sr.exportToString().split(';', 1)[0]}")
                print(f"  Output CRS WKT: {actual_sr.exportToString().split(';', 1)[0]}")
                raise RuntimeError(f'Output CRS mismatch: expected {crs_label(expected_sr)}, got {crs_label(actual_sr)}.')
            # Rename within the same geodatabase instead of copying the features.
            arcpy.management.Rename(staging_fc, output_fc, 'FeatureClass')
        final_count = count
        print(f"  CRS verified: {actual_sr.name} (WKID: {actual_sr.factoryCode})")
        print(f"  Successfully extracted and verified {final_count:,} / {total:,} features")
        print(f"  Geometry type: {geometry_type}")
        return True
    except Exception as exc:
        print(f"  Extraction failed for layer {layer_id}: {exc}")
        return False
    finally:
        if temp_json and os.path.exists(temp_json):
            try:
                os.remove(temp_json)
            except OSError:
                pass
        if staging_fc:
            try:
                if arcpy.Exists(staging_fc):
                    arcpy.management.Delete(staging_fc)
            except Exception:
                print(f"  Could not remove temporary feature class: {staging_fc}")


def extract_all_layers(service_url, output_gdb, layer_ids=None, where=WHERE_CLAUSE,
                       batch_size=BATCH_SIZE, existing=EXISTING_OUTPUT, service_info=None):
    """
    Extract all layers or specific layers from the service
    """

    try:
        # Get service metadata if it was not retrieved during setup
        if service_info is None:
            service_info = request_json(requests, service_url, {'f': 'json'})
        # Create output geodatabase if it doesn't exist
        if not arcpy.Exists(output_gdb):
            gdb_path = os.path.dirname(output_gdb)
            gdb_name = os.path.basename(output_gdb)

            # Create directory if it doesn't exist
            if not os.path.exists(gdb_path):
                os.makedirs(gdb_path)
                print(f"Created directory: {gdb_path}")
                # Pretty sure this should work

            arcpy.management.CreateFileGDB(gdb_path, gdb_name)
            print(f"Created geodatabase: {output_gdb}")
        else:
            print(f"Using existing geodatabase: {output_gdb}")

        # Get layers to extract..
        all_layers = get_layers(service_info)

        if layer_ids is not None:
            # Filter to only requested layers
            layers = [l for l in all_layers if l['id'] in layer_ids]
            print(f"\nExtracting {len(layers)} specified layer(s) out of {len(all_layers)} total layers")
        else:
            layers = all_layers
            print(f"\nExtracting all {len(layers)} layers")

        if not layers:
            print("No layers found to extract!")
            return

        # track results
        success_count = 0
        fail_count = 0
        skipped_count = 0
        empty_count = 0
        failed_ids = []

        # extract each layer
        for i, layer in enumerate(layers, 1):
            layer_id = layer['id']
            layer_name = layer['name'].replace(' ', '_').replace('-', '_')
            # Remove special characters that aren't allowed in feature class names
            layer_name = ''.join(c for c in layer_name if c.isalnum() or c == '_')

            # Create valid feature class name
            layer_name = arcpy.ValidateTableName(layer_name or f'Layer_{layer_id}', output_gdb)
            output_fc = os.path.join(output_gdb, layer_name)
            if arcpy.Exists(output_fc) and existing == 'unique':
                output_fc = arcpy.CreateUniqueName(layer_name, output_gdb)

            print(f"\n[{i}/{len(layers)}] {'='*60}")
            print(f"Layer ID: {layer_id}")
            print(f"Layer Name: {layer['name']}")
            print(f"Output: {output_fc}")
            print(f"{'='*60}") # <_<

            if arcpy.Exists(output_fc):
                print("  Skipping existing feature class.")
                skipped_count += 1
                continue
            result = extract_layer_data(service_url, layer_id, output_fc, where, batch_size)
            if result is True:
                success_count += 1
            elif result is None:
                empty_count += 1
            else:
                fail_count += 1
                failed_ids.append(layer_id)

        # Summary
        print(f"\n\n{'='*70}")
        print("EXTRACTION COMPLETE!") # YAY!!!
        print(f"{'='*70}")
        print(f"✓ Successfully extracted: {success_count} layer(s)")
        if fail_count > 0:
            print(f"✗ Failed: {fail_count} layer(s). IDs: {', '.join(map(str, failed_ids))}")
        if empty_count:
            print(f"No matching features: {empty_count} layer(s)")
        if skipped_count:
            print(f"Skipped existing: {skipped_count} layer(s)")
        print(f"📁 Output location: {output_gdb}")
        print(f"{'='*70}")

    except Exception as e:
        print(f"\n✗ Error during extraction: {e}")
        import traceback
        traceback.print_exc()


def main():
    """
    Main execution function
    """
    try:
        print("=" * 70)
        print("ArcGIS REST Service Data Extractor")
        print("Fork by CMO, City of Saint Paul, MN")        
        print("Original by Christopher Pickett - 10-20-2025")
        print("=" * 70)
        settings = ('', '', None, WHERE_CLAUSE, BATCH_SIZE, EXISTING_OUTPUT)
        while True:
            # Get user inputs
            service_url, output_gdb, layer_ids, where, batch_size, existing, service_info = get_user_inputs(*settings)
            settings = (service_url, output_gdb, layer_ids, where, batch_size, existing)
            # Confirm with user
            print(f"\n{'='*70}")
            print("CONFIGURATION SUMMARY")
            print(f"{'='*70}")
            print(f"Service URL: {service_url}")
            print(f"Output GDB: {output_gdb}")
            if layer_ids:
                print(f"Layer IDs: {', '.join(map(str, layer_ids))}")
            else:
                print("Extracting: All layers")
            print(f"SQL WHERE clause: {where}")
            print(f"Batch size: {batch_size}")
            print(f"Existing feature classes: {existing}")
            print(f"Output CRS: {OUTPUT_WKID or 'Native layer CRS'}")
            print(f"{'='*70}")

            proceed = input("\nProceed with extraction? (yes/no): ").strip().lower()
            if proceed in ['yes', 'y']:
                # Start extraction
                print(f"\n{'='*70}")
                print("STARTING EXTRACTION...")
                print(f"{'='*70}")
                extract_all_layers(*settings, service_info=service_info)
            else:
                print("Extraction cancelled by user.")
            if input("\nChange settings or run another extraction? (yes/no): ").strip().lower() not in ('yes', 'y'):
                break
    except KeyboardInterrupt:
        print("\n\nExtraction cancelled by user (Ctrl+C)")
    except Exception as e:
        print(f"\n✗ Unexpected error: {e}")
        import traceback
        traceback.print_exc()


# Run the script
if __name__ == "__main__":
    main()

# MIT License
# Original author: Christopher Pickett
# Modified to support additional service types and extraction settings.
# https://github.com/cpickett101/arcgis-rest-extractor
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.