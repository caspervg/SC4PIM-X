---
title: Dependency Scanner
---

# Dependency Scanner

To scan a lot, open its `.SC4Lot` Property Page, right-click the property table, and select **List Dependencies**.

## Local Scan Results

<img src="/SC4PIM-X/img/manual/dependencies.png" alt="The Dependencies dialog for a Maxis lot" className="manual-screenshot" />

SC4PIM-X checks all Buildings, Props, Flora, Foundations, Textures, Models, Icons, Queries, Sounds, and SC4Paths referenced by the lot:

- **Found**: Present in your loaded Plugins or Maxis game folders. Shows the local filename.
- **Missing**: Not found in your loaded folders.
- **Ignored**: Built-in or non-essential resource.

Use the filter controls at the top to filter by status (*All*, *Found*, *Missing*, *Ignored*) or resource type (*Buildings*, *Props*, *Textures*, *Models*).

## Identify Packages from the Catalog

1. Click **Identify packages** to look up dependencies in the SC4 Dependency Catalog database (by exact TGI or Instance ID).
2. Review matched packages and links in the right-hand summary pane.
3. Click **Copy to clipboard** (`Ctrl+C`) to copy the formatted dependency list.
