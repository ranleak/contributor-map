# GitHub Contributor Map Generator
A simple Python CLI utility for creating a contributor map for a given Github repo. Library (API) version coming soon.

An interactive Python tool that:
1. Queries the GitHub API to fetch all contributors of a repository and their contribution counts.
2. Downloads their GitHub avatars.
3. Packs their circular profile pictures visually, scaling them proportional to their contributions.
4. Generates a high-quality visualization (JPG with white background or PNG with transparency).

It currently requires only three dependencies, so please install them:
```
pip install requests rich pillow
```
