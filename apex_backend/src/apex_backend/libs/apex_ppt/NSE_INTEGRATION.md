# NSE Presentation Integration

This document describes the NSE presentation design integration into the Apex PPT generation pipeline.

## Overview

The NSE (National Stock Exchange) presentation design has been integrated into the Apex PPT system based on the `NSE_AIML_Policy_SCOT_Approval_6862.pptx` presentation. This integration provides:

- **NSE Blue Theme**: Professional blue color scheme matching NSE branding
- **NSE Dark Blue Theme**: Higher contrast version for emphasis
- **NSE Professional Theme**: Corporate-neutral design with NSE branding

## Theme Details

### NSE Blue (`nse_blue`)
- **Background**: White (`#FFFFFF`)
- **Title Color**: Deep NSE Blue (`#003366`)
- **Subtitle Color**: Bright NSE Blue (`#0066CC`)
- **Body Color**: Dark Gray (`#333333`)
- **Accent Color**: NSE Blue (`#0066CC`)
- **Secondary Accent**: Lighter NSE Blue (`#0099CC`)
- **Muted Color**: Medium Gray (`#666666`)

### NSE Dark Blue (`nse_dark_blue`)
- **Background**: White (`#FFFFFF`)
- **Title Color**: Very Deep NSE Blue (`#002244`)
- **Subtitle Color**: Medium NSE Blue (`#0055AA`)
- **Body Color**: Dark Gray (`#333333`)
- **Accent Color**: Medium NSE Blue (`#0055AA`)
- **Secondary Accent**: Lighter NSE Blue (`#0077CC`)
- **Muted Color**: Dark Gray (`#555555`)

### NSE Professional (`nse_professional`)
- **Background**: White (`#FFFFFF`)
- **Title Color**: Dark Navy (`#1A1A2E`)
- **Subtitle Color**: Deep Blue (`#16213E`)
- **Body Color**: Dark Gray (`#333333`)
- **Accent Color**: NSE Red (`#E94560`)
- **Secondary Accent**: Dark Blue (`#0F3460`)
- **Muted Color**: Medium Gray (`#666666`)

## Usage

### Using NSE Theme in PPT Generation

```python
from apex_ppt.pipeline import run_pipeline

# The NSE theme is automatically applied when using the NSE design
# To explicitly use an NSE theme, set the theme in your deck configuration

# Example: Generate a presentation with NSE Blue theme
result = run_pipeline(
    user_query="Create a presentation about NSE AIML Policy",
    store=your_store,
    conversation_history=[],
    callbacks=your_callbacks,
)
```

### Using NSE Design Configuration

The NSE design configuration is stored in `pptx_templates/nse_design.json`:

```json
{
  "apply_design_json": true,
  "title_font": "Calibri",
  "body_font": "Calibri",
  "title_slide_title_pt": 44,
  "title_slide_subtitle_pt": 22,
  "content_title_pt": 28,
  "content_body_pt": 17,
  "content_bullet_pt": 17,
  "title_color": "#003366",
  "subtitle_color": "#0066CC",
  "body_color": "#333333",
  "accent_color": "#0066CC",
  "content_title_bold": true,
  "apply_to_user_template": false
}
```

### Environment Variables

You can configure NSE presentation behavior using environment variables:

| Variable | Description | Default |
|----------|-------------|---------|
| `NSE_PPT_THEME` | Theme to use (nse_blue, nse_dark_blue, nse_professional) | `nse_blue` |
| `NSE_PPT_ENABLED` | Enable NSE design (1/true/yes) | `false` |
| `NSE_PPT_BASE_TEMPLATE` | Path to custom base template PPTX | None |

### Using NSE Styling Helpers

```python
from apex_ppt.nse_styling import apply_nse_styling, get_nse_theme_colors

# Apply NSE styling to a deck
styled_deck = apply_nse_styling(deck, theme_name="nse_blue")

# Get theme colors
colors = get_nse_theme_colors("nse_blue")
# Returns: {"bg_color": "#FFFFFF", "title_color": "#003366", ...}
```

## Integration with Existing Features

The NSE theme integration is fully compatible with existing Apex PPT features:

- **Layouts**: All existing slide layouts work with NSE themes
- **Charts**: NSE color palette is applied to charts
- **Tables**: NSE colors are used for table styling
- **Speaker Notes**: NSE styling applies to speaker notes

## Customization

To customize the NSE theme:

1. Edit `pptx_templates/nse_design.json` to modify colors, fonts, and sizes
2. Or create a new theme in `apex_ppt/nse_theme.py`
3. Update the theme registry in `apex_ppt/themes.py`

## Files

- `apex_ppt/nse_theme.py` - NSE theme definitions
- `apex_ppt/nse_config.py` - NSE configuration helpers
- `apex_ppt/nse_styling.py` - NSE styling application helpers
- `pptx_templates/nse_design.json` - NSE design configuration
- `pptx_templates/nse_base.pptx` - NSE base template (optional)

## Migration from Existing Themes

To migrate from an existing theme to NSE:

1. Set `NSE_PPT_THEME=nse_blue` in your environment
2. Or update the theme in your deck configuration
3. Regenerate presentations to apply NSE styling

## Support

For issues or questions about NSE presentation integration, contact the Apex team.