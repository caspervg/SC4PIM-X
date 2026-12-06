---
title: Glossary
---

# Glossary

These words have one meaning in this guide and in SC4PIM-X. Each entry links to the SC4 Encyclopaedia
page for that topic, or to the community source where no wiki page exists.

| Term | Meaning |
|---|---|
| **ATC** | Animation Texture Collection. A file that holds the frames of an animated prop. See [ATC](https://wiki.sc4evermore.com/atc). |
| **BAT** | Building Architect Tool, the GMax gamepack that exports game-ready models. The term also names the model it produces. See [Building Architect Tool](https://wiki.sc4evermore.com/building-architect-tool). In SC4PIM-X this means a `.SC4Model` you can place on a lot. |
| **DBPF** | DataBase Packed File, the package format SimCity 4 uses. SC4PIM-X reads `.dat`, `.SC4Lot`, `.SC4Desc`, and `.SC4Model` files. See [DBPF](https://wiki.sc4evermore.com/dbpf). |
| **Entry** | One item inside a package: an exemplar, a model, a texture, an LTEXT, or an icon. The package index lists each entry by type, group, and instance. See [DBDF](https://wiki.sc4evermore.com/dbdf). |
| **Exemplar** | A set of properties that describes a game object, for example a building or a lot. See [Exemplar](https://wiki.sc4evermore.com/exemplar) and [Exemplar properties](https://wiki.sc4evermore.com/exemplar-properties). |
| **FSH / MultiFSH** | A texture file (Frank's Shape). A MultiFSH holds one image per zoom level. See [FSH](https://wiki.sc4evermore.com/fsh) and [FSH Format](https://wiki.sc4evermore.com/fsh-format). |
| **GID** | Group ID, the value that marks content as yours. See [Type Group Instance](https://wiki.sc4evermore.com/type-group-instance). SC4PIM-X uses your GID for new author-scoped resources. |
| **Growable lot** | A lot that grows on its own in an RCI zone when the growth conditions are met. See [Growable](https://wiki.sc4evermore.com/growable) and [Growth Stage](https://wiki.sc4evermore.com/growth-stage). |
| **IID** | Instance ID, the number that identifies one resource inside a group. See [Type Group Instance](https://wiki.sc4evermore.com/type-group-instance). |
| **LTEXT** | Language Text, a multilingual text entry. Game names and descriptions use LTEXT references. See [LTEXT](https://wiki.sc4evermore.com/ltext). |
| **OccupantGroups** | Property `0xAA1DD396`. It lists the game menus, building styles, tilesets, and groups a building belongs to. See [Occupant Groups](https://wiki.sc4evermore.com/occupant-groups). |
| **Ploppable lot** | A lot the player places by hand from a game menu. See [Ploppable](https://wiki.sc4evermore.com/ploppable). |
| **Prop family** | A group of members that share one Family ID (`0x27812870`). The game selects one member when the lot develops. See [Creating Prop Families by Jeronij](https://community.simtropolis.com/omnibus/simcity-4/reference/creating-prop-families-by-jeronij-r387/). |
| **QFS** | RefPack compression used for DBPF entries. SC4PIM-X can compress an entry when it saves. See [DBPF Compression](https://wiki.sc4evermore.com/dbpf-compression). |
| **RKT0 / RKT1 / RKT4** | Resource Key Type properties (`0x27812820`, `0x27812821`, `0x27812825`). They tell the game which model or texture group to read. See [Exemplar properties](https://wiki.sc4evermore.com/exemplar-properties). |
| **SC4Desc** | A package file that holds a descriptor exemplar. See [Exemplar](https://wiki.sc4evermore.com/exemplar). |
| **SC4Lot** | A package file that holds a lot exemplar and its lot objects. See [Lot](https://wiki.sc4evermore.com/lot) and [LotConfigPropertyLotObject](https://wiki.sc4evermore.com/lotconfigpropertylotobject). |
| **SC4Model / S3D** | A 3D model file. `.SC4Model` is the package entry; S3D is the model data. See [S3D](https://wiki.sc4evermore.com/s3d). |
| **SC4Path** | A line-oriented network path resource, used by transit networks. See [SC4Path](https://wiki.sc4evermore.com/sc4path) and [SC4Path Format](https://wiki.sc4evermore.com/sc4path-format). |
| **Submenus DLL** | The game plugin that builds building menus. SC4PIM-X edits its menu assignments. See [memo33/submenus-dll](https://github.com/memo33/submenus-dll) and the [Simtropolis thread](https://community.simtropolis.com/forums/topic/763010-submenus-dll/). |
| **T21** | A Network Lot exemplar (Exemplar Type `0x21`). It puts props and flora on network tiles, for example street trees and traffic lights. See [Network Lots (T21) Overview](../t21/overview). |
| **Tileset** | An architectural style group (the four Maxis styles). The game only grows a building whose tileset is active in Building Style Control. See [Tileset](https://wiki.sc4evermore.com/tileset) and [Building Style Control](https://wiki.sc4evermore.com/building-style-control). |
| **TGI** | Type, Group, Instance: the three numbers that identify a resource. See [Type Group Instance](https://wiki.sc4evermore.com/type-group-instance). |
| **TSEC** | The Transit Switch cluster of building properties (`0xE90E25A1`, `0xE90E25A2`, `0xE90E25A3`). It tells the traffic simulator which travel types a Sim can change inside a building. See [Exemplar properties](https://wiki.sc4evermore.com/exemplar-properties). |
| **User override package** | A package that repeats the IDs of a source exemplar. The load order decides which one the game uses. See [Exemplar](https://wiki.sc4evermore.com/exemplar). |
