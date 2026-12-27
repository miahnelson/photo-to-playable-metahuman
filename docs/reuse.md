# Reuse decisions

## Body fitting and verification

* [MediaPipe](https://github.com/google-ai-edge/mediapipe) (Apache 2.0) supplies local Pose and Face Mesh landmark inference. Install the Python package with its bundled models. No hosted inference or token is required. [OpenCV's Hugging Face pose model](https://huggingface.co/opencv/pose_estimation_mediapipe) is also Apache 2.0 but expects a separate detector. Use the complete MediaPipe pipeline here.
* [Trimesh](https://github.com/mikedh/trimesh) (MIT) supplies plane intersections for the generated UE body. [SMPL-Anthropometry](https://github.com/DavidBoja/SMPL-Anthropometry) has MIT code but uses different topology and separately licensed body models. No SMPL files are needed.
* [Humanoit](https://github.com/azakhary/humanoit/blob/main/docs/reference-fit.md) is the closest multi-view workflow. Its MIT editor uses a separate browser application and private assets. Adopt its distinction between fixed and inferred measurements and its multi-view review approach. Keep the existing UE editor solver.
* [VibeMetaHumans](https://github.com/kevinpbuckley/VibeMetaHumans) (MIT) already exposes measurement controls and reports changes. Our existing UE scripts call the same underlying editor subsystem. [MetahumanMaker](https://github.com/TREE-Ind/MetahumanMaker) (MIT original code) is an alternative for mesh wrapping and multi-view face refinement, with separate asset terms.
* [Anny](https://github.com/naver/anny) has Apache 2.0 code and CC0 base assets, but optional dependencies and data have separate terms. [SAM 3D Body](https://github.com/facebookresearch/sam-3d-body) requires separately requested checkpoints under the SAM license. Neither is needed to measure a calibrated turnaround.

Libraries are installed as dependencies. No third-party models or character content are vendored. Measurement and geometric verification run locally. Unreal, MetaHuman and their online services retain their own terms.
