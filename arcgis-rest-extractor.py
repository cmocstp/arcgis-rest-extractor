"""

ArcGIS REST Services Extractor

Based on Christopher Picket's arcgis-rest-extractor (2025): https://github.com/cpickett101/arcgis-rest-extractor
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
# import re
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
                    existing=EXISTING_OUTPUT)

""" # Default settings
SERVICE_URL = "" # e.g. /services/Roads/MapServer
OUTPUT_GDB = "" # e.g. Roads.gdb


GEOMETRY_TYPES = {"esriGeometryPoint", "esriGeometryMultipoint",
                  "esriGeometryPolyline", "esriGeometryPolygon"}

def normalize_url(value):
    "Enter an ArcGIS REST MapServer or FeatureServer URL."
    parts = 
    urlsplit(value.strip())"""







"""
#    print("Created by Christopher Pickett - 10-20-2025")
#    print("For any errors, go to https://github.com/cpickett101/arcgis-rest-extractor")   

def get_user_inputs():
    """
    Get user inputs for service URL and output location
    """
    print("=" * 70)
    print("ArcGIS REST Service Data Extractor")
    print("Created by Christopher Pickett - 10-20-2025")
    print("For any errors, go to https://github.com/cpickett101/arcgis-rest-extractor")   
    print("=" * 70)
    
    # Get Service URL
    print("\nEnter the ArcGIS REST MapServer URL:")
    print("Example: https://server/arcgis/rest/services/Folder/ServiceName/MapServer")
    service_url = input("Service URL: ").strip()
    
    # Remove trailing slash if present
    if service_url.endswith('/'):
        service_url = service_url[:-1]
    
    # Get Output Geodatabase path
    print("\nEnter the output file geodatabase path:")
    print("Example: C:\\GIS_Data\\MyData.gdb")
    output_gdb = input("Output GDB: ").strip()
    
    # Remove quotes if user copied path with quotes
    output_gdb = output_gdb.strip('"').strip("'")
    
    # Ask if user wants to extract all layers or specific ones
    print("\nDo you want to extract:")
    print("1. All layers")
    print("2. Specific layer(s) by ID")
    choice = input("Enter choice (1 or 2): ").strip()
    
    layer_ids = None
    if choice == '2':
        print("\nEnter layer ID(s) to extract (comma-separated):")
        print("Example: 0,5,10 or just 22")
        layer_input = input("Layer ID(s): ").strip()
        try:
            layer_ids = [int(x.strip()) for x in layer_input.split(',')]
        except ValueError:
            print("Invalid layer IDs. Extracting all layers instead.")
            layer_ids = None
    
    return service_url, output_gdb, layer_ids


def verify_service_url(service_url):
    """
    Verify that the service URL is accessible
    """
    try:
        print(f"\nVerifying service URL: {service_url}")
        response = requests.get(f"{service_url}?f=json", timeout=10)
        response.raise_for_status()
        service_info = response.json()
        
        print(f"✓ Service accessible: {service_info.get('mapName', 'Unknown')}")
        return True
    except requests.exceptions.RequestException as e:
        print(f"✗ Error accessing service: {e}")
        return False
    except Exception as e:
        print(f"✗ Error verifying service: {e}")
        return False


def get_layer_geometry_type(service_url, layer_id):
    """Get the geometry type for a specific layer"""
    try:
        layer_url = f"{service_url}/{layer_id}?f=json"
        response = requests.get(layer_url, timeout=10)
        response.raise_for_status()
        layer_info = response.json()
        return layer_info.get('geometryType', None)
    except Exception as e:
        print(f"Error getting geometry type for layer {layer_id}: {e}")
        return None


def request_json(session, url, params=None, post=False):
    """Read ArcGIS JSON, retrying transient network/server failures."""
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
                    '; '.join(error.get('details') or []))
                if error.get('code') in (429, 500, 502, 503, 504):
                    raise requests.exceptions.RequestException(message)
                raise RuntimeError(message)
            return data
        except (requests.exceptions.RequestException, ValueError) as exc:
            if attempt == MAX_ATTEMPTS - 1:
                raise
            print(f"  Request failed; retrying ({attempt + 2}/{MAX_ATTEMPTS}): {exc}")
            time.sleep(2 ** attempt)


def fetch_feature_batches(session, query_url, object_ids, oid_field):
    """Yield complete batches; split truncated responses instead of losing rows."""
    params = {
        'objectIds': ','.join(map(str, object_ids)),
        'outFields': '*', 'returnGeometry': 'true',
        'f': 'json', 'outSR': str(OUTPUT_WKID)
    }
    data = request_json(session, query_url, params, post=True)
    features = data.get('features')
    if not isinstance(features, list):
        raise RuntimeError('Query response did not contain a feature list.')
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
                'changed during extraction; rerun to obtain a complete export.')
        midpoint = len(object_ids) // 2
        # Discard this incomplete response and retry both smaller groups.
        yield from fetch_feature_batches(
            session, query_url, object_ids[:midpoint], oid_field)
        yield from fetch_feature_batches(
            session, query_url, object_ids[midpoint:], oid_field)
        return
    yield data


def extract_layer_data(service_url, layer_id, output_fc):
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
            query_url = f"{layer_url}/query"
            print(f"  Retrieving all object IDs for layer {layer_id}...")
            id_data = request_json(session, query_url, {
                'where': '1=1', 'returnIdsOnly': 'true', 'f': 'json'
            }, post=True)
            if not isinstance(id_data.get('objectIds'), list):
                raise RuntimeError('Service did not return an object ID list.')
            if id_data.get('exceededTransferLimit'):
                raise RuntimeError('Service truncated the object ID list; cannot verify completeness.')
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
                return False
            service_limit = int(layer_info.get('maxRecordCount') or BATCH_SIZE)
            batch_size = max(1, min(BATCH_SIZE, service_limit))
            print(f"  Found {total:,} features; downloading up to {batch_size:,} per request.")
            completed = 0
            with tempfile.NamedTemporaryFile(
                    mode='w', encoding='utf-8', suffix='.json',
                    prefix=f'rest_layer_{layer_id}_',
                    dir=arcpy.env.scratchFolder, delete=False) as stream:
                temp_json = stream.name
                for start in range(0, total, batch_size):
                    for data in fetch_feature_batches(
                            session, query_url,
                            object_ids[start:start + batch_size], oid_field):
                        if completed == 0:
                            header = {key: value for key, value in data.items()
                                      if key not in ('features', 'exceededTransferLimit')}
                            header.setdefault('geometryType', geometry_type)
                            header.setdefault('fields', layer_info['fields'])
                            header.setdefault('spatialReference', {'wkid': OUTPUT_WKID})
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
        arcpy.conversion.JSONToFeatures(temp_json, staging_fc)
        count = int(arcpy.management.GetCount(staging_fc)[0])
        if count != total:
            raise RuntimeError(f'Output count mismatch: {count:,} / {total:,}.')
        arcpy.management.CopyFeatures(staging_fc, output_fc)
        final_count = int(arcpy.management.GetCount(output_fc)[0])
        if final_count != total:
            raise RuntimeError(f'Final output count mismatch: {final_count:,} / {total:,}.')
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


def extract_all_layers(service_url, output_gdb, layer_ids=None):
    """
    Extract all layers or specific layers from the map service
    """
    
    # Get service metadata
    metadata_url = f"{service_url}?f=json"
    
    try:
        response = requests.get(metadata_url, timeout=10)
        response.raise_for_status()
        service_info = response.json()
        
        # Create output geodatabase if it doesn't exist
        if not arcpy.Exists(output_gdb):
            gdb_path = os.path.dirname(output_gdb)
            gdb_name = os.path.basename(output_gdb)
            
            # Create directory if it doesn't exist
            if not os.path.exists(gdb_path):
                os.makedirs(gdb_path)
                print(f"Created directory: {gdb_path}")
            
            arcpy.management.CreateFileGDB(gdb_path, gdb_name)
            print(f"Created geodatabase: {output_gdb}")
        else:
            print(f"Using existing geodatabase: {output_gdb}")
        
        # Get layers to extract
        all_layers = service_info.get('layers', [])
        
        if layer_ids:
            # Filter to only requested layers
            layers = [l for l in all_layers if l['id'] in layer_ids]
            print(f"\nExtracting {len(layers)} specified layer(s) out of {len(all_layers)} total layers")
        else:
            layers = all_layers
            print(f"\nExtracting all {len(layers)} layers")
        
        if not layers:
            print("No layers found to extract!")
            return
        
        # Track results
        success_count = 0
        fail_count = 0
        
        # Extract each layer
        for i, layer in enumerate(layers, 1):
            layer_id = layer['id']
            layer_name = layer['name'].replace(' ', '_').replace('-', '_')
            
            # Remove special characters that aren't allowed in feature class names
            layer_name = ''.join(c for c in layer_name if c.isalnum() or c == '_')
            
            # Create valid feature class name
            layer_name = arcpy.ValidateTableName(layer_name, output_gdb)
            output_fc = os.path.join(output_gdb, layer_name)
            
            print(f"\n[{i}/{len(layers)}] {'='*60}")
            print(f"Layer ID: {layer_id}")
            print(f"Layer Name: {layer['name']}")
            print(f"Output: {output_fc}")
            print(f"{'='*60}")
            
            if extract_layer_data(service_url, layer_id, output_fc):
                success_count += 1
            else:
                fail_count += 1
        
        # Summary
        print(f"\n\n{'='*70}")
        print("EXTRACTION COMPLETE!")
        print(f"{'='*70}")
        print(f"✓ Successfully extracted: {success_count} layer(s)")
        if fail_count > 0:
            print(f"✗ Failed: {fail_count} layer(s)")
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
        # Get user inputs
        service_url, output_gdb, layer_ids = get_user_inputs()
        
        # Verify service is accessible
        if not verify_service_url(service_url):
            print("\n✗ Cannot proceed - service is not accessible")
            return
        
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
        print(f"{'='*70}")
        
        proceed = input("\nProceed with extraction? (yes/no): ").strip().lower()
        if proceed not in ['yes', 'y']:
            print("Extraction cancelled by user.")
            return
        
        # Start extraction
        print(f"\n{'='*70}")
        print("STARTING EXTRACTION...")
        print(f"{'='*70}")
        
        extract_all_layers(service_url, output_gdb, layer_ids)
        
    except KeyboardInterrupt:
        print("\n\nExtraction cancelled by user (Ctrl+C)")
    except Exception as e:
        print(f"\n✗ Unexpected error: {e}")
        import traceback
        traceback.print_exc()


# Run the script
if __name__ == "__main__":
    main()
"""