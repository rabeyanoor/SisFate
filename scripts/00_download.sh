#!/usr/bin/env bash
# Download the ReSisTrace GEO archive (GSE223003_RAW.tar, 462 MB; 16 samples x {UMIcounts, cell_info}).
# The separate GSE223003_drug_perturbed_* files are a different experiment (no lineage labels) and are not needed.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/raw
TAR=data/GSE223003_RAW.tar
if [ ! -s "$TAR" ]; then
  curl -fL -o "$TAR" "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE223003&format=file"
fi
tar -xf "$TAR" -C data/raw
n=$(ls data/raw/GSM*_ReSisTrace_*.tsv.gz | wc -l)
echo "extracted $n ReSisTrace files (expected 32)"
[ "$n" -eq 32 ]

# MSigDB gene-set collections for the signature atlas (scripts/37_signature_atlas.py), CC BY 4.0
mkdir -p data/ref
for f in h.all c4.3ca c2.cgp; do
  g=data/ref/$f.v2024.1.Hs.symbols.gmt
  [ -s "$g" ] || curl -fsSL -o "$g" "https://data.broadinstitute.org/gsea-msigdb/msigdb/release/2024.1.Hs/$f.v2024.1.Hs.symbols.gmt"
done
