<!-- Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md. -->
# Knowledge engine icons

These files are byte-exact copies of brand assets vendored from
`@lobehub/icons-static-svg` (MIT), kept locally so the Knowledge Center keeps
working offline. Per-file provenance and sha256 are registered in
`sources.json` in this directory; the MIT license text ships in
`web/public/provider-icons/LICENSE.lobehub`.

- llamaindex-color.svg — LlamaIndex
- obsidian-color.svg — Obsidian

Engines without a license-clean brand asset (GraphRAG, LightRAG, PageIndex,
Tencent ima, MarginNote) deliberately render the neutral Lucide `Database`
glyph; their previous assets were application store avatars or website
captures without an explicit redistribution license.

Do not add brand assets without an explicit redistribution license. The
repository hygiene check `scripts/check_brand_assets.py` fails on any file
here that is not registered in `sources.json` with a matching sha256.

The product/vendor marks remain the property of their respective owners; the
marks identify the engine and imply no endorsement.
