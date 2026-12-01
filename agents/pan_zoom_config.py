def pan_zoom_config():
    """
    Define pan/zoom configuration for slide animations.
    
    This function defines the keyframe configurations for:
    - Banner slides (multiple photos): Continuous zoom in/out
    - Single photo slides: Zoom in → pause → zoom out
    
    The configuration follows the pattern used in the existing codebase:
    - Keyframe percentages define the animation progression
    - Durations are calculated based on audio/video duration
    - Animation easing ensures smooth transitions
    
    Returns:
        dict: Configuration dictionary with keyframe definitions
    """
    return {
        'banner': {
            'keyframes': {
                'kenBurnsBanner': {
                    '0%': 'scale(1.0)',
                    '50%': 'scale(1.06)',
                    '100%': 'scale(1.0)'
                },
                'kenBurnsZoomIn': {
                    '0%': 'scale(1.0)',
                    '100%': 'scale(1.22)'
                },
                'kenBurnsZoomOut': {
                    '0%': 'scale(1.22)',
                    '100%': 'scale(1.0)'
                }
            },
            'duration_factor': 1.0,  # Multiplier for base duration
            'easing': 'ease-out'
        },
        'single_photo': {
            'keyframes': {
                'kenBurnsSinglePhoto': {
                    '0%': 'scale(1.0)',
                    '40%': 'scale(1.22)',
                    '55%': 'scale(1.22)',
                    '100%': 'scale(1.0)'
                }
            },
            'pause_duration_ms': 2000,
            'easing': 'ease-out'
        }
    }