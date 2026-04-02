# USDLib

A comprehensive Python library for Universal Scene Description (USD) workflows, specifically designed for VFX and animation pipelines using Autodesk Maya. This library provides a collection of tools and utilities for exporting scene components, managing USD hierarchies, and integrating with common renderers.

## Features

- **Maya Integration:** Specialized exporters for models, rigs, cameras, controllers, and point caches.
- **Renderer Support:** Custom look export and assignment logic for:
  - **Arnold** (v5.3, v5.4)
  - **Redshift**
  - **VRay**
- **Pipeline Tools:** Utilities for managing asset information, checking publish paths, and updating reference paths.
- **Automated Exports:** Support for various pipeline stages:
  - Animation (Shot exports)
  - Layout (JSON and Prim exports)
  - Asset Prim & Pre-Prim exports
  - CFX, FX, Crowd, and MatchMove exports
- **USD Preview:** Support for creating `UsdPreviewSurface` shaders.

## Repository Structure

- `maya/usd/`: Maya-specific USD export scripts and renderer implementations.
- `common/usd/`: Core USD logic, general utilities, and pipeline-agnostic export functions.
- `common/usd/pipeline/`: Pipeline-specific export scripts for shots, assets, and sequences.

## Installation

Add the root of this repository to your `PYTHONPATH`:

```bash
export PYTHONPATH=$PYTHONPATH:/path/to/USDLib
```

Ensure you have the required USD plugins loaded in Maya (e.g., `mayaUsdPlugin`).

## Usage Examples

### Maya Base Exporter

```python
from maya.usd import maya_export

exporter = maya_export.MayaUsdExporter(
    export_path="C:/path/to/export.usd",
    frame_range=[1001, 1050],
    export_selected=True
)
# Configure options
exporter.exportUVs = True
# Execute export (specific implementation may vary by subclass)
```

### Arnold Look Export

```python
from maya.usd.arnold.v5_4 import looks_export

# Initialize and run Arnold-specific look export
```

## Dependencies

- Python 2.7 or 3.x (depending on your Maya version)
- Autodesk Maya
- USD SDK / `pxr` module
- [Avalon/OpenPype](https://github.com/pypeclub/openpype) (referenced in certain pipeline utilities)

## License

This project is licensed under the [MIT License](LICENSE).
