"""Cellpose-SAM's masks, cut by the March 2026 pipeline's own steps: chains as cells.

Found on 1 Dec 2026, scoring every segmenter on lab outlines (docs/claude/segmentation.md): Cellpose-SAM outlines a chain
of *B. subtilis* well and takes it as ONE cell, and so does every Omnipose model; the March pipeline's steps
(`recipe_march.meshes_from_masks`: split at a constriction, else a long mask as a chain, each piece a capsule) cut it. The
two together score F1 0.69 at IoU 0.5 on two microscopes, against 0.10 and 0.35 for the masks alone.

Its sizes are PIXELS (a capsule 6.5 to 16 px wide, a chain from 40 px on), measured at 106 nm per pixel: at another pixel
size the gates do not fit the cells, which the model's label says. No Omnipose is needed: the masks are Cellpose-SAM's
(`segment.config_for`, as it runs them) and the steps are plain numpy and scikit-image.
"""
from __future__ import annotations

from .recipe_march import meshes_from_masks

__all__ = ["NAME", "LABEL", "MODEL", "MASK_THRESHOLD", "FLOW_THRESHOLD", "meshes_from_masks"]

NAME = "cpsam_chains"
LABEL = "Cellpose-SAM, chains cut (B. subtilis, 100 nm pixels)"
MODEL = "cpsam"
MASK_THRESHOLD = 0.0
FLOW_THRESHOLD = 0.4
