"""Abre EcoAcuario_Realismo_VR en la escena EEVEE de recorrido: la vista de escritorio coincide con lo que muestra el Meta Quest 3."""
import bpy, json
from pathlib import Path
HERE = Path(__file__).resolve().parent
def configure():
    scene = bpy.data.scenes.get('EcoAcuario - Recorrido')
    if not scene:
        return None
    for window in bpy.context.window_manager.windows:
        window.scene = scene
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                space = area.spaces.active
                space.shading.type = 'RENDERED'
                space.shading.use_scene_world_render = True
                space.shading.use_scene_lights_render = True
                space.overlay.show_overlays = False
                space.show_gizmo = False
                space.clip_end = 20000
                space.region_3d.view_perspective = 'CAMERA'
                space.region_3d.view_camera_zoom = 0
                area.tag_redraw()
    xr = bpy.context.window_manager.xr_session_settings
    status = {'file': bpy.data.filepath, 'scene': scene.name, 'engine': scene.render.engine,
              'vr_shading': xr.shading.type, 'vr_scene_world': xr.shading.use_scene_world,
              'vr_scene_lights': xr.shading.use_scene_lights,
              'vr_start': getattr(xr.base_pose_object, 'name', None)}
    try:
        (HERE / 'vista_interactiva.json').write_text(json.dumps(status, indent=2), encoding='utf8')
    except OSError:
        pass
    return None
bpy.app.timers.register(configure, first_interval=1.0)
