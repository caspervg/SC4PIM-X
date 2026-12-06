"""Shader support for SC4-style S3D preview lighting."""
import math

import numpy
from OpenGL.GL import (
    GL_FRAGMENT_SHADER,
    GL_INVALID_INDEX,
    GL_LINK_STATUS,
    GL_STREAM_DRAW,
    GL_TRUE,
    GL_UNIFORM_BUFFER,
    GL_VERTEX_SHADER,
    glBindBuffer,
    glBindBufferBase,
    glBindVertexArray,
    glBufferData,
    glBufferSubData,
    glDeleteBuffers,
    glDeleteProgram,
    glDeleteVertexArrays,
    glGenBuffers,
    glGenVertexArrays,
    glGetProgramInfoLog,
    glGetProgramiv,
    glGetUniformBlockIndex,
    glGetUniformLocation,
    glUniform1f,
    glUniform1i,
    glUniform3f,
    glUniform4f,
    glUniformBlockBinding,
    glUniformMatrix3fv,
    glUniformMatrix4fv,
    glUseProgram,
)
from OpenGL.GL.shaders import compileProgram, compileShader

# OpenGL 3.3 guarantees GL_MAX_UNIFORM_BLOCK_SIZE >= 16384 bytes (256 mat4s).
MAX_S3D_INSTANCES = 256
_INSTANCE_UBO_BINDING = 0
_INSTANCE_UBO_BYTES = MAX_S3D_INSTANCES * 16 * 4


def _compile_program(*shaders):
    """compileProgram wrapper that binds a temporary VAO.

    macOS Core Profile raises ShaderValidationError if no VAO is bound during
    glValidateProgram, which PyOpenGL calls inside compileProgram.
    """
    tmp_vao = int(glGenVertexArrays(1))
    glBindVertexArray(tmp_vao)
    try:
        return compileProgram(*shaders)
    finally:
        glBindVertexArray(0)
        glDeleteVertexArrays(1, [tmp_vao])


def _normalize(vec3):
    length = math.sqrt(sum(component * component for component in vec3))
    if length <= 1.0e-6:
        return (0.0, 1.0, 0.0)
    return tuple(component / length for component in vec3)


# Approximate the proven Mac GetModelLight/GetColor path:
# GetColor(terrainNormal) -> lerp toward white by (1 - terrainShadowAmount)
# -> multiply by current global light color.
DAY_PRESET = {
    'global_color': (1.0, 1.0, 1.0),
    'ambient_color': (0.05, 0.05, 0.05),
    'sun_dir': _normalize((-1.0, 1.0, 1.0)),
    'sun_color': (1.0, 1.0, 0.8),
    'sky_dir': _normalize((1.0, 0.5, -1.0)),
    'sky_color': (0.0, 0.1, 0.5),
    'terrain_normal': (0.0, 1.0, 0.0),
    'terrain_shadow_amount': 0.40,
    'use_environment_map': False,
    'environment_color': (1.0, 1.0, 1.0),
}

NIGHT_PRESET = {
    'global_color': (0.50, 0.50, 0.50),
    'ambient_color': (0.05, 0.05, 0.05),
    'sun_dir': _normalize((-1.0, 1.0, 1.0)),
    'sun_color': (1.0, 1.0, 0.8),
    'sky_dir': _normalize((1.0, 0.5, -1.0)),
    'sky_color': (0.0, 0.1, 0.5),
    'terrain_normal': (0.0, 1.0, 0.0),
    'terrain_shadow_amount': 0.40,
    'use_environment_map': False,
    'environment_color': (1.0, 1.0, 1.0),
}


VERTEX_SHADER = """
#version 330 core

// Explicit core-profile attributes and CPU-computed matrices keep all model
// draws on the same hardware path on Windows, Linux and macOS.
layout(location = 0) in vec3 a_position;
layout(location = 1) in vec3 a_normal;
layout(location = 2) in vec2 a_texcoord;

uniform mat4 u_mvp;
uniform int u_instanced;

layout(std140) uniform InstanceTransforms {
    mat4 u_instance_mvp[256];
};

out vec2 v_texcoord;

void main(void)
{
    mat4 model_mvp = u_instanced != 0 ? u_instance_mvp[gl_InstanceID] : u_mvp;
    v_texcoord = a_texcoord;
    gl_Position = model_mvp * vec4(a_position, 1.0);
}
"""


FRAGMENT_SHADER = """
#version 330 core

uniform sampler2D u_texture;
uniform sampler2D u_night_texture;
uniform int u_night;
uniform vec3 u_global_color;
uniform vec3 u_ambient_color;
uniform vec3 u_sun_dir;
uniform vec3 u_sun_color;
uniform vec3 u_sky_dir;
uniform vec3 u_sky_color;
uniform vec3 u_terrain_normal;
uniform float u_terrain_shadow_amount;
uniform int u_use_environment_map;
uniform vec3 u_environment_color;
uniform float u_prelit;
uniform float u_emissive;
uniform int u_alpha_func;
uniform float u_alpha_threshold;
uniform int u_textured;

in vec2 v_texcoord;
out vec4 out_color;

bool alpha_passes(float alpha)
{
    if (u_alpha_func == 0) return false;
    if (u_alpha_func == 1) return alpha < u_alpha_threshold;
    if (u_alpha_func == 2) return abs(alpha - u_alpha_threshold) <= (1.0 / 255.0);
    if (u_alpha_func == 3) return alpha <= u_alpha_threshold;
    if (u_alpha_func == 4) return alpha > u_alpha_threshold;
    if (u_alpha_func == 5) return abs(alpha - u_alpha_threshold) > (1.0 / 255.0);
    if (u_alpha_func == 6) return alpha >= u_alpha_threshold;
    return true;
}

vec3 sc4_getcolor(vec3 normal)
{
    if (u_use_environment_map != 0)
        return clamp(u_environment_color, 0.0, 1.0);
    float sun_amount = max(dot(normal, normalize(u_sun_dir)), 0.0);
    float sky_amount = max(dot(normal, normalize(u_sky_dir)), 0.0);
    vec3 lit = u_ambient_color;
    lit += sun_amount * u_sun_color;
    lit += sky_amount * u_sky_color;
    return clamp(lit, 0.0, 1.0);
}

vec3 sc4_getmodellight()
{
    vec3 base = sc4_getcolor(normalize(u_terrain_normal));
    vec3 shadow_lifted = mix(base, vec3(1.0, 1.0, 1.0), 1.0 - u_terrain_shadow_amount);
    return clamp(shadow_lifted * u_global_color, 0.0, 1.0);
}

void main(void)
{
    vec4 texel = u_textured != 0 ? texture(u_texture, v_texcoord) : vec4(1.0, 0.0, 0.0, 1.0);
    if (!alpha_passes(texel.a))
        discard;
    // Framebuffer-blended materials (light flares / lit windows) are
    // self-illuminated: keep them full-bright so their glow is not dimmed by
    // night lighting and washed out under additive blending.
    float unlit = max(u_prelit, u_emissive);
    vec3 lighting = mix(sc4_getmodellight(), vec3(1.0, 1.0, 1.0), unlit);
    out_color = vec4(texel.rgb * lighting, texel.a);
    // Nightlights: the game's second texture layer in decal mode. It goes over
    // the lit colour, so lit windows keep full brightness; the day alpha stays.
    if (u_textured != 0 && u_night != 0) {
        vec4 night = texture(u_night_texture, v_texcoord);
        out_color.rgb = mix(out_color.rgb, night.rgb, night.a);
    }
}
"""


def _create_instance_ubo(program):
    block_index = glGetUniformBlockIndex(program, 'InstanceTransforms')
    if block_index != GL_INVALID_INDEX:
        glUniformBlockBinding(program, block_index, _INSTANCE_UBO_BINDING)
    ubo = int(glGenBuffers(1))
    glBindBuffer(GL_UNIFORM_BUFFER, ubo)
    glBufferData(GL_UNIFORM_BUFFER, _INSTANCE_UBO_BYTES, None, GL_STREAM_DRAW)
    glBindBuffer(GL_UNIFORM_BUFFER, 0)
    return ubo


class SC4LightingProgram:
    """Small wrapper around the S3D preview lighting shader."""

    def __init__(self):
        self.program = _compile_program(
            compileShader(VERTEX_SHADER, GL_VERTEX_SHADER),
            compileShader(FRAGMENT_SHADER, GL_FRAGMENT_SHADER),
        )
        if glGetProgramiv(self.program, GL_LINK_STATUS) != GL_TRUE:
            raise RuntimeError(glGetProgramInfoLog(self.program))
        self._uniforms = {
            'texture': glGetUniformLocation(self.program, 'u_texture'),
            'night_texture': glGetUniformLocation(self.program, 'u_night_texture'),
            'night': glGetUniformLocation(self.program, 'u_night'),
            'global_color': glGetUniformLocation(self.program, 'u_global_color'),
            'ambient_color': glGetUniformLocation(self.program, 'u_ambient_color'),
            'sun_dir': glGetUniformLocation(self.program, 'u_sun_dir'),
            'sun_color': glGetUniformLocation(self.program, 'u_sun_color'),
            'sky_dir': glGetUniformLocation(self.program, 'u_sky_dir'),
            'sky_color': glGetUniformLocation(self.program, 'u_sky_color'),
            'terrain_normal': glGetUniformLocation(self.program, 'u_terrain_normal'),
            'terrain_shadow_amount': glGetUniformLocation(self.program, 'u_terrain_shadow_amount'),
            'use_environment_map': glGetUniformLocation(self.program, 'u_use_environment_map'),
            'environment_color': glGetUniformLocation(self.program, 'u_environment_color'),
            'prelit': glGetUniformLocation(self.program, 'u_prelit'),
            'emissive': glGetUniformLocation(self.program, 'u_emissive'),
            'mvp': glGetUniformLocation(self.program, 'u_mvp'),
            'instanced': glGetUniformLocation(self.program, 'u_instanced'),
            'alpha_func': glGetUniformLocation(self.program, 'u_alpha_func'),
            'alpha_threshold': glGetUniformLocation(self.program, 'u_alpha_threshold'),
            'textured': glGetUniformLocation(self.program, 'u_textured'),
        }
        self._instance_ubo = _create_instance_ubo(self.program)
        # Identity of the lighting_state dict whose values are currently
        # uploaded. Uniforms persist in the program object, so when the same
        # (cached, immutable) dict comes back the ~12 lighting uploads are
        # skipped — with per-exemplar states deduped to a handful of shared
        # dicts this drops lighting uploads from per-mesh to per-transition.
        self._current_lighting = None
        self._bound = False
        self._instanced_mode = None
        self._material_state = None

    def _use(self):
        if not self._bound:
            glUseProgram(self.program)
            self._bound = True

    def _set_lighting(self, lighting_state):
        if lighting_state is self._current_lighting:
            return
        self._current_lighting = lighting_state
        glUniform1i(self._uniforms['texture'], 0)
        glUniform1i(self._uniforms['night_texture'], 1)
        self._set_vec3('global_color', lighting_state['global_color'])
        self._set_vec3('ambient_color', lighting_state['ambient_color'])
        self._set_vec3('sun_dir', lighting_state['sun_dir'])
        self._set_vec3('sun_color', lighting_state['sun_color'])
        self._set_vec3('sky_dir', lighting_state['sky_dir'])
        self._set_vec3('sky_color', lighting_state['sky_color'])
        self._set_vec3('terrain_normal', lighting_state['terrain_normal'])
        glUniform1f(
            self._uniforms['terrain_shadow_amount'],
            float(lighting_state['terrain_shadow_amount']),
        )
        glUniform1i(
            self._uniforms['use_environment_map'],
            1 if lighting_state.get('use_environment_map') else 0,
        )
        self._set_vec3(
            'environment_color', lighting_state.get('environment_color', (1.0, 1.0, 1.0)),
        )
        glUniform1f(self._uniforms['prelit'], 1.0 if lighting_state.get('prelit') else 0.0)

    def bind(self, lighting_state, mvp, normal_matrix=None):
        self._use()
        self._set_lighting(lighting_state)
        if self._instanced_mode != 0:
            glUniform1i(self._uniforms['instanced'], 0)
            self._instanced_mode = 0
        self._upload_explicit_matrices(mvp, normal_matrix)

    def bind_instanced(self, lighting_state, mvps, normal_matrices=None):
        """Bind lighting plus up to MAX_S3D_INSTANCES per-instance transforms."""
        count = len(mvps)
        if count == 0 or count > MAX_S3D_INSTANCES:
            raise ValueError(
                f'S3D instance batch must contain 1..{MAX_S3D_INSTANCES} transforms'
            )
        if normal_matrices is not None and len(normal_matrices) != count:
            raise ValueError(
                f'S3D instance batch must contain 1..{MAX_S3D_INSTANCES} matching transforms'
            )
        self._use()
        self._set_lighting(lighting_state)
        if self._instanced_mode != 1:
            glUniform1i(self._uniforms['instanced'], 1)
            self._instanced_mode = 1
        mvp_data = numpy.ascontiguousarray(
            numpy.asarray(mvps, dtype=numpy.float32).transpose(0, 2, 1)
        )
        glBindBufferBase(GL_UNIFORM_BUFFER, _INSTANCE_UBO_BINDING, self._instance_ubo)
        glBufferSubData(GL_UNIFORM_BUFFER, 0, mvp_data.nbytes, mvp_data)

    def set_material(self, alpha_func=7, alpha_threshold=0.0, textured=True,
                     emissive=False, night=False):
        state = (int(alpha_func), float(alpha_threshold), 1 if textured else 0, 1.0 if emissive else 0.0,
                 1 if night else 0)
        if state == self._material_state:
            return
        self._material_state = state
        glUniform1i(self._uniforms['alpha_func'], state[0])
        glUniform1f(self._uniforms['alpha_threshold'], state[1])
        glUniform1i(self._uniforms['textured'], state[2])
        glUniform1f(self._uniforms['emissive'], state[3])
        glUniform1i(self._uniforms['night'], state[4])

    def _upload_explicit_matrices(self, mvp, normal_matrix=None):
        """Upload caller-computed math matrices (row-major -> transpose=GL_TRUE)."""
        mvp = numpy.ascontiguousarray(mvp, dtype=numpy.float32)
        glUniformMatrix4fv(self._uniforms['mvp'], 1, GL_TRUE, mvp)

    def unbind(self):
        self._bound = False
        glUseProgram(0)

    def release_gl(self):
        self._bound = False
        if getattr(self, '_instance_ubo', 0):
            glDeleteBuffers(1, [self._instance_ubo])
            self._instance_ubo = 0
        if self.program:
            glDeleteProgram(self.program)
            self.program = 0

    def _set_vec3(self, name, value):
        glUniform3f(self._uniforms[name], float(value[0]), float(value[1]), float(value[2]))


SHADOW_VERTEX_SHADER = """
#version 330 core

layout(location = 0) in vec3 a_position;
layout(location = 1) in vec3 a_normal;   // unused; kept for VAO layout parity
layout(location = 2) in vec2 a_texcoord;

uniform mat4 u_mvp;
uniform int u_instanced;

layout(std140) uniform InstanceTransforms {
    mat4 u_instance_mvp[256];
};

out vec2 v_texcoord;

void main(void)
{
    mat4 model_mvp = u_instanced != 0 ? u_instance_mvp[gl_InstanceID] : u_mvp;
    v_texcoord = a_texcoord;
    gl_Position = model_mvp * vec4(a_position, 1.0);
}
"""


SHADOW_FRAGMENT_SHADER = """
#version 330 core

uniform sampler2D u_texture;
uniform int u_alpha_func;
uniform float u_alpha_threshold;
uniform int u_textured;
uniform vec4 u_uv_bounds;

in vec2 v_texcoord;
out vec4 out_color;

bool alpha_passes(float alpha)
{
    if (u_alpha_func == 0) return false;
    if (u_alpha_func == 1) return alpha < u_alpha_threshold;
    if (u_alpha_func == 2) return abs(alpha - u_alpha_threshold) <= (1.0 / 255.0);
    if (u_alpha_func == 3) return alpha <= u_alpha_threshold;
    if (u_alpha_func == 4) return alpha > u_alpha_threshold;
    if (u_alpha_func == 5) return abs(alpha - u_alpha_threshold) > (1.0 / 255.0);
    if (u_alpha_func == 6) return alpha >= u_alpha_threshold;
    return true;
}

void main(void)
{
    const float bounds_epsilon = 0.00001;
    if (u_textured != 0 &&
        (v_texcoord.x < u_uv_bounds.x - bounds_epsilon ||
         v_texcoord.y < u_uv_bounds.y - bounds_epsilon ||
         v_texcoord.x > u_uv_bounds.z + bounds_epsilon ||
         v_texcoord.y > u_uv_bounds.w + bounds_epsilon))
        discard;
    // The model's prerendered texture alpha is the silhouette: a fragment that
    // passes the model's own alpha test belongs to the caster and casts shadow.
    float alpha = u_textured != 0 ? texture(u_texture, v_texcoord).a : 1.0;
    if (!alpha_passes(alpha))
        discard;
    // Colour writes are disabled during coverage accumulation. A value is
    // still required by GLSL, but the caller composites the profile colour
    // exactly once through the completed stencil mask.
    out_color = vec4(1.0);
}
"""


class SC4ShadowProgram:
    """Projective ground-decal shadow caster with an alpha-masked silhouette.

    Mirrors the ``SC4LightingProgram`` draw interface (``bind_instanced`` /
    ``set_material`` / ``unbind``) so it can be passed straight to
    ``S3DMesh.draw``/``draw_instanced``. The mesh supplies a fitted ground
    receiver decal; this program preserves texture-alpha discard while the
    caller records surviving fragments in a stencil coverage mask.
    """

    def __init__(self):
        self.program = _compile_program(
            compileShader(SHADOW_VERTEX_SHADER, GL_VERTEX_SHADER),
            compileShader(SHADOW_FRAGMENT_SHADER, GL_FRAGMENT_SHADER),
        )
        if glGetProgramiv(self.program, GL_LINK_STATUS) != GL_TRUE:
            raise RuntimeError(glGetProgramInfoLog(self.program))
        self._uniforms = {
            'texture': glGetUniformLocation(self.program, 'u_texture'),
            'mvp': glGetUniformLocation(self.program, 'u_mvp'),
            'instanced': glGetUniformLocation(self.program, 'u_instanced'),
            'alpha_func': glGetUniformLocation(self.program, 'u_alpha_func'),
            'alpha_threshold': glGetUniformLocation(self.program, 'u_alpha_threshold'),
            'textured': glGetUniformLocation(self.program, 'u_textured'),
            'uv_bounds': glGetUniformLocation(self.program, 'u_uv_bounds'),
        }
        self._instance_ubo = _create_instance_ubo(self.program)
        self._texture_initialized = False
        self._bound = False
        self._instanced_mode = None
        self._material_state = None
        self._uv_bounds_state = None

    def _use(self):
        if not self._bound:
            glUseProgram(self.program)
            self._bound = True
        if not self._texture_initialized:
            self._texture_initialized = True
            glUniform1i(self._uniforms['texture'], 0)

    def bind(self, lighting_state, mvp, normal_matrix=None):
        self._use()
        if self._instanced_mode != 0:
            glUniform1i(self._uniforms['instanced'], 0)
            self._instanced_mode = 0
        mvp = numpy.ascontiguousarray(mvp, dtype=numpy.float32)
        glUniformMatrix4fv(self._uniforms['mvp'], 1, GL_TRUE, mvp)

    def bind_instanced(self, lighting_state, mvps, normal_matrices=None):
        count = len(mvps)
        if count == 0 or count > MAX_S3D_INSTANCES:
            raise ValueError(
                f'shadow instance batch must contain 1..{MAX_S3D_INSTANCES} transforms'
            )
        self._use()
        if self._instanced_mode != 1:
            glUniform1i(self._uniforms['instanced'], 1)
            self._instanced_mode = 1
        mvp_data = numpy.ascontiguousarray(
            numpy.asarray(mvps, dtype=numpy.float32).transpose(0, 2, 1)
        )
        glBindBufferBase(GL_UNIFORM_BUFFER, _INSTANCE_UBO_BINDING, self._instance_ubo)
        glBufferSubData(GL_UNIFORM_BUFFER, 0, mvp_data.nbytes, mvp_data)

    def set_material(self, alpha_func=7, alpha_threshold=0.0, textured=True,
                     emissive=False, night=False):
        state = (int(alpha_func), float(alpha_threshold), 1 if textured else 0)
        if state == self._material_state:
            return
        self._material_state = state
        glUniform1i(self._uniforms['alpha_func'], state[0])
        glUniform1f(self._uniforms['alpha_threshold'], state[1])
        glUniform1i(self._uniforms['textured'], state[2])

    def set_uv_bounds(self, bounds):
        state = (float(bounds[0]), float(bounds[1]), float(bounds[2]), float(bounds[3]))
        if state == self._uv_bounds_state:
            return
        self._uv_bounds_state = state
        glUniform4f(self._uniforms['uv_bounds'], state[0], state[1], state[2], state[3])

    def unbind(self):
        self._bound = False
        glUseProgram(0)

    def release_gl(self):
        self._bound = False
        if getattr(self, '_instance_ubo', 0):
            glDeleteBuffers(1, [self._instance_ubo])
            self._instance_ubo = 0
        if self.program:
            glDeleteProgram(self.program)
            self.program = 0


def approximate_model_light(lighting_state):
    """CPU-side counterpart to the preview shader's GetModelLight approximation."""
    if lighting_state.get('use_environment_map'):
        base = [
            min(max(float(channel), 0.0), 1.0)
            for channel in lighting_state.get('environment_color', (1.0, 1.0, 1.0))
        ]
    else:
        terrain_normal = _normalize(lighting_state['terrain_normal'])
        sun_dir = _normalize(lighting_state['sun_dir'])
        sky_dir = _normalize(lighting_state['sky_dir'])
        sun_amount = max(sum(a * b for a, b in zip(terrain_normal, sun_dir)), 0.0)
        sky_amount = max(sum(a * b for a, b in zip(terrain_normal, sky_dir)), 0.0)
        base = []
        for ambient, sun, sky in zip(
            lighting_state['ambient_color'],
            lighting_state['sun_color'],
            lighting_state['sky_color'],
        ):
            base.append(min(max(ambient + sun_amount * sun + sky_amount * sky, 0.0), 1.0))
    shadow_mix = 1.0 - float(lighting_state['terrain_shadow_amount'])
    lit = []
    for channel, global_channel in zip(base, lighting_state['global_color']):
        value = channel + (1.0 - channel) * shadow_mix
        lit.append(min(max(value * global_channel, 0.0), 1.0))
    return tuple(lit)
