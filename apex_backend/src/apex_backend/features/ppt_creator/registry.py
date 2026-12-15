"""
PPT Creator template registry.

This module implements the template registry that loads and validates
manifests, templates, and skills for different meeting types.
"""

import os
import yaml
from pathlib import Path
from typing import Dict, Optional
from .config import get_ppt_settings
from .schemas import Manifest
from .errors import PptTemplateMismatchError

class TemplateRegistry:
    """
    Registry for PPT templates, manifests, and skills.

    The registry loads manifests from PPT_MANIFESTS_DIR at startup,
    caches them in memory, and provides validation against templates.
    """

    def __init__(self):
        """Initialize the registry with empty cache."""
        self.settings = get_ppt_settings()
        self._manifests: Dict[str, Manifest] = {}
        self._loaded = False

    def load_all(self) -> None:
        """
        Load all manifests from the manifests directory.

        Raises:
            FileNotFoundError: If manifests directory doesn't exist
            PptTemplateMismatchError: If manifest validation fails
        """
        if not self.settings.creator_enabled:
            return

        if self._loaded:
            return

        manifests_dir = Path(self.settings.manifests_dir)
        if not manifests_dir.exists():
            raise FileNotFoundError(f"Manifests directory not found: {manifests_dir}")

        # Load all YAML files from manifests directory
        for yaml_file in manifests_dir.glob("*.yaml"):
            try:
                with open(yaml_file, "r", encoding="utf-8") as f:
                    manifest_data = yaml.safe_load(f)

                manifest = Manifest(**manifest_data)
                self._manifests[manifest.meeting_id] = manifest

            except yaml.YAMLError as e:
                raise PptTemplateMismatchError(
                    f"Invalid YAML in manifest {yaml_file}: {str(e)}",
                    str(yaml_file),
                    str(yaml_file)
                )
            except Exception as e:
                raise PptTemplateMismatchError(
                    f"Error loading manifest {yaml_file}: {str(e)}",
                    str(yaml_file),
                    str(yaml_file)
                )

        self._loaded = True

    def get_manifest(self, meeting_id: str) -> Optional[Manifest]:
        """
        Get a manifest by meeting ID.

        Args:
            meeting_id: Meeting identifier (e.g., 'scot', 'arb')

        Returns:
            Manifest object or None if not found
        """
        if not self._loaded:
            self.load_all()

        return self._manifests.get(meeting_id)

    def list_meeting_ids(self) -> list[str]:
        """
        List all available meeting IDs.

        Returns:
            List of meeting IDs
        """
        if not self._loaded:
            self.load_all()

        return list(self._manifests.keys())

    def validate_template(self, manifest: Manifest) -> None:
        """
        Validate that a template matches its manifest.

        This is a stub for Phase 1. Phase 2 will implement full
        template introspection.

        Args:
            manifest: Manifest to validate

        Raises:
            PptTemplateMismatchError: If validation fails
        """
        template_path = Path(self.settings.templates_dir) / manifest.template_file
        if not template_path.exists():
            raise PptTemplateMismatchError(
                f"Template file not found: {manifest.template_file}",
                str(template_path),
                str(Path(self.settings.manifests_dir) / f"{manifest.meeting_id}.yaml")
            )

        # Phase 1: Basic validation only
        # Phase 2 will add layout and placeholder validation
        if not manifest.template_file.endswith(".pptx"):
            raise PptTemplateMismatchError(
                f"Template file must be .pptx, got {manifest.template_file}",
                str(template_path),
                str(Path(self.settings.manifests_dir) / f"{manifest.meeting_id}.yaml")
            )

# Global registry instance
registry = TemplateRegistry()