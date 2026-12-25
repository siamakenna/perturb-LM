# Input provenance and use

The replay uses original source files on the authorized device. This directory supplies code, expected digests and provider locations. It contains no source observations, descriptions, embeddings, trained weights or identifiable outputs.

## CPJUMP1

[Chandrasekaran and colleagues](https://github.com/jump-cellpainting/2024_Chandrasekaran_NatureMethods_CPJUMP1/tree/56845c7d4dc322652952783d91dae0ffef47829f) provide the profiles. The twelve file hashes are pinned in the [manifest](manifests/cp.json). The [selection configuration](https://github.com/jump-cellpainting/2024_Chandrasekaran_NatureMethods_CPJUMP1/blob/56845c7d4dc322652952783d91dae0ffef47829f/config_files/config_compounds_crispr_orf_feature_select.yml#L48-L176) and [profiling recipe](https://github.com/jump-cellpainting/profiling-recipe/blob/342789895ec349a16ed38ccee1d6385e89063029/profiles/profile.py#L215-L294) document shared upstream feature selection. Downstream plate separation does not undo this dependency. The metadata-only census does not score numeric morphology features.

## RxRx3-core

We used the RxRx3-core dataset, available from Recursion Pharmaceuticals at [www.rxrx.ai](https://www.rxrx.ai/rxrx3-core), pursuant to [Recursion Pharmaceutical's licensing terms](https://huggingface.co/datasets/recursionpharma/rxrx3-core/blob/main/LICENSE). Under this license, Recursion Pharmaceuticals disclaims all representations and warranties with respect to such dataset.

The original files were kept unchanged. The analysis used these materials for filtering, standardization, aggregation, retrieval, local model fits and derived diagnostic comparisons. The [pinned revision](https://huggingface.co/datasets/recursionpharma/rxrx3-core/tree/89aedc798bf33e6f51cc8c6363009d9ffed69e31) supplies the metadata, CellProfiler features and OpenPhenom embeddings. None of these files are distributed here. No provider endorsement is implied.

Review the agreement before download, use or sharing. Its permitted-purpose restrictions, including Section 3, and the equivalent terms required for any covered derivative technology in Section 7 remain applicable. The replay confers no additional rights to the dataset or to any derivative technology.

## Annotation sources

- [The UniProt Consortium](https://www.uniprot.org/help/license) supplies reviewed human UniProtKB entries, release 2026_04. The local pilot selects annotation fields and screens descriptions. The live export is pinned by its full-file hash.
- [HGNC](https://www.genenames.org/about/license/) supplies the complete gene set dated 18 December 2026. The direct gene-group comparison uses approved symbols and group identifiers. The [archive](https://www.genenames.org/download/archive/) can help locate older versions.

Use [the input checker](inputs.py) for the size and digest of every snapshot. Preserve provider attribution and complete any required review before sharing new findings.
