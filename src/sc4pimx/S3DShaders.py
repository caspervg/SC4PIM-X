"""GLSL programs for the S3D preview lighting and projective shadows."""
import math

import numpy
from OpenGL.GL import (
    GL_FRAGMENT_SHADER, GL_INVALID_INDEX, GL_LINK_STATUS, GL_STREAM_DRAW, GL_TRUE, GL_UNIFORM_BUFFER,
    GL_VERTEX_SHADER, glBindBuffer, glBindBufferBase, glBindVertexArray, glBufferData, glBufferSubData,
    glDeleteBuffers, glDeleteProgram, glDeleteVertexArrays, glGenBuffers, glGenVertexArrays, glGetProgramInfoLog,
    glGetProgramiv, glGetUniformBlockIndex, glGetUniformLocation, glUniform1f, glUniform1i, glUniform3f, glUniform4f,
    glUniformBlockBinding, glUniformMatrix4fv, glUseProgram,
)
from OpenGL.GL.shaders import compileProgram, compileShader

# GL 3.3 guarantees a 16 KiB uniform block, i.e. 256 mat4.
MAX_S3D_INSTANCES = 256
_INSTANCE_UBO_BINDING = 0
_INSTANCE_UBO_BYTES = MAX_S3D_INSTANCES * 16 * 4


def _normalize(vec3):
    length = math.sqrt(sum(c * c for c in vec3))
    if length <= 1.0e-6:
        return (0.0, 1.0, 0.0)
    return tuple(c / length for c in vec3)


# Modelled on the Mac game's GetModelLight/GetColor.
DAY_PRESET = {
    "global_color": (1.0, 1.0, 1.0),
    "ambient_color": (0.05, 0.05, 0.05),
    "sun_dir": _normalize((-1.0, 1.0, 1.0)),
    "sun_color": (1.0, 1.0, 0.8),
    "sky_dir": _normalize((1.0, 0.5, -1.0)),
    "sky_color": (0.0, 0.1, 0.5),
    "terrain_normal": (0.0, 1.0, 0.0),
    "terrain_shadow_amount": 0.40,
    "use_environment_map": False,
    "environment_color": (1.0, 1.0, 1.0),
}
NIGHT_PRESET = {**DAY_PRESET, "global_color": (0.50, 0.50, 0.50)}
_LIGHT_VECTORS = ("global_color", "ambient_color", "sun_dir", "sun_color", "sky_dir", "sky_color", "terrain_normal")

VERTEX_SHADER = SHADOW_VERTEX_SHADER = """#version 330 core
layout(location = 0) in vec3 a_position;
layout(location = 1) in vec3 a_normal;
layout(location = 2) in vec2 a_texcoord;
uniform mat4 u_mvp;
uniform int u_instanced;
layout(std140) uniform InstanceTransforms { mat4 u_instance_mvp[256]; };
out vec2 v_texcoord;
void main() {
    v_texcoord = a_texcoord;
    gl_Position = (u_instanced != 0 ? u_instance_mvp[gl_InstanceID] : u_mvp) * vec4(a_position, 1.0);
}
"""

_FRAGMENT_HEAD = """#version 330 core
uniform sampler2D u_texture;
uniform int u_alpha_func;
uniform float u_alpha_threshold;
uniform int u_textured;
in vec2 v_texcoord;
out vec4 out_color;
bool alpha_passes(float a) {
    float t = u_alpha_threshold, step8 = 1.0 / 255.0;
    switch (u_alpha_func) {
        case 0: return false;
        case 1: return a < t;
        case 2: return abs(a - t) <= step8;
        case 3: return a <= t;
        case 4: return a > t;
        case 5: return abs(a - t) > step8;
        case 6: return a >= t;
    }
    return true;
}
"""

FRAGMENT_SHADER = _FRAGMENT_HEAD + """
uniform sampler2D u_night_texture;
uniform int u_night;
uniform vec3 u_global_color, u_ambient_color, u_sun_dir, u_sun_color, u_sky_dir, u_sky_color;
uniform vec3 u_terrain_normal, u_environment_color;
uniform float u_terrain_shadow_amount, u_prelit, u_emissive;
uniform int u_use_environment_map;
vec3 model_light() {
    vec3 base;
    if (u_use_environment_map != 0) {
        base = u_environment_color;
    } else {
        vec3 n = normalize(u_terrain_normal);
        base = u_ambient_color + max(dot(n, normalize(u_sun_dir)), 0.0) * u_sun_color
            + max(dot(n, normalize(u_sky_dir)), 0.0) * u_sky_color;
    }
    base = clamp(base, 0.0, 1.0);
    return clamp(mix(base, vec3(1.0), 1.0 - u_terrain_shadow_amount) * u_global_color, 0.0, 1.0);
}
void main() {
    // red marks a missing texture
    vec4 texel = u_textured != 0 ? texture(u_texture, v_texcoord) : vec4(1.0, 0.0, 0.0, 1.0);
    if (!alpha_passes(texel.a)) discard;
    vec3 light = mix(model_light(), vec3(1.0), max(u_prelit, u_emissive));
    out_color = vec4(texel.rgb * light, texel.a);
    // night lights are a decal over the lit colour; the day alpha stays
    if (u_textured != 0 && u_night != 0) {
        vec4 night = texture(u_night_texture, v_texcoord);
        out_color.rgb = mix(out_color.rgb, night.rgb, night.a);
    }
}
"""

SHADOW_FRAGMENT_SHADER = _FRAGMENT_HEAD + """
uniform vec4 u_uv_bounds;
void main() {
    const float eps = 0.00001;
    if (u_textured != 0 && (any(lessThan(v_texcoord, u_uv_bounds.xy - eps))
            || any(greaterThan(v_texcoord, u_uv_bounds.zw + eps))))
        discard;
    if (!alpha_passes(u_textured != 0 ? texture(u_texture, v_texcoord).a : 1.0)) discard;
    out_color = vec4(1.0);  // colour writes are off; the caller composites through the stencil mask
}
"""


def _compile_program(*shaders):
    # macOS core profile fails validation inside compileProgram unless a VAO is bound.
    vao = int(glGenVertexArrays(1))
    glBindVertexArray(vao)
    try:
        return compileProgram(*shaders)
    finally:
        glBindVertexArray(0)
        glDeleteVertexArrays(1, [vao])


class _InstancedProgram:
    def __init__(self, vertex, fragment, uniforms):
        self.program = _compile_program(compileShader(vertex, GL_VERTEX_SHADER),
                                        compileShader(fragment, GL_FRAGMENT_SHADER))
        if glGetProgramiv(self.program, GL_LINK_STATUS) != GL_TRUE:
            raise RuntimeError(glGetProgramInfoLog(self.program))
        names = ["texture", "mvp", "instanced", "alpha_func", "alpha_threshold", "textured", *uniforms]
        self._uniforms = {name: glGetUniformLocation(self.program, "u_" + name) for name in names}
        block = glGetUniformBlockIndex(self.program, "InstanceTransforms")
        if block != GL_INVALID_INDEX:
            glUniformBlockBinding(self.program, block, _INSTANCE_UBO_BINDING)
        self._instance_ubo = int(glGenBuffers(1))
        glBindBuffer(GL_UNIFORM_BUFFER, self._instance_ubo)
        glBufferData(GL_UNIFORM_BUFFER, _INSTANCE_UBO_BYTES, None, GL_STREAM_DRAW)
        glBindBuffer(GL_UNIFORM_BUFFER, 0)
        self._bound = False
        self._instanced_mode = None
        self._material_state = None

    def _use(self):
        if not self._bound:
            glUseProgram(self.program)
            self._bound = True

    def _set_instanced(self, mode):
        if self._instanced_mode != mode:
            glUniform1i(self._uniforms["instanced"], mode)
            self._instanced_mode = mode

    def _upload_matrix(self, mvp):
        # math matrices are row-major, hence transpose=GL_TRUE
        glUniformMatrix4fv(self._uniforms["mvp"], 1, GL_TRUE, numpy.ascontiguousarray(mvp, dtype=numpy.float32))

    def _upload_instances(self, mvps):
        data = numpy.ascontiguousarray(numpy.asarray(mvps, dtype=numpy.float32).transpose(0, 2, 1))
        glBindBufferBase(GL_UNIFORM_BUFFER, _INSTANCE_UBO_BINDING, self._instance_ubo)
        glBufferSubData(GL_UNIFORM_BUFFER, 0, data.nbytes, data)

    def unbind(self):
        self._bound = False
        glUseProgram(0)

    def release_gl(self):
        self._bound = False
        if getattr(self, "_instance_ubo", 0):
            glDeleteBuffers(1, [self._instance_ubo])
            self._instance_ubo = 0
        if self.program:
            glDeleteProgram(self.program)
            self.program = 0


class SC4LightingProgram(_InstancedProgram):
    def __init__(self):
        super().__init__(VERTEX_SHADER, FRAGMENT_SHADER, (
            "night_texture", "night", *_LIGHT_VECTORS, "terrain_shadow_amount", "use_environment_map",
            "environment_color", "prelit", "emissive"))
        self._current_lighting = None

    def _set_lighting(self, state):
        # State dicts are cached and immutable, and uniforms persist: upload only when the dict changes.
        if state is self._current_lighting:
            return
        self._current_lighting = state
        uniforms = self._uniforms
        glUniform1i(uniforms["texture"], 0)
        glUniform1i(uniforms["night_texture"], 1)
        for name in _LIGHT_VECTORS:
            self._set_vec3(name, state[name])
        glUniform1f(uniforms["terrain_shadow_amount"], float(state["terrain_shadow_amount"]))
        glUniform1i(uniforms["use_environment_map"], 1 if state.get("use_environment_map") else 0)
        self._set_vec3("environment_color", state.get("environment_color", (1.0, 1.0, 1.0)))
        glUniform1f(uniforms["prelit"], 1.0 if state.get("prelit") else 0.0)

    def _set_vec3(self, name, value):
        glUniform3f(self._uniforms[name], float(value[0]), float(value[1]), float(value[2]))

    def bind(self, lighting_state, mvp, normal_matrix=None):
        self._use()
        self._set_lighting(lighting_state)
        self._set_instanced(0)
        self._upload_matrix(mvp)

    def bind_instanced(self, lighting_state, mvps, normal_matrices=None):
        count = len(mvps)
        if count == 0 or count > MAX_S3D_INSTANCES:
            raise ValueError(f"S3D instance batch must contain 1..{MAX_S3D_INSTANCES} transforms")
        if normal_matrices is not None and len(normal_matrices) != count:
            raise ValueError(f"S3D instance batch must contain 1..{MAX_S3D_INSTANCES} matching transforms")
        self._use()
        self._set_lighting(lighting_state)
        self._set_instanced(1)
        self._upload_instances(mvps)

    def set_material(self, alpha_func=7, alpha_threshold=0.0, textured=True, emissive=False, night=False):
        state = (int(alpha_func), float(alpha_threshold), 1 if textured else 0, 1.0 if emissive else 0.0,
                 1 if night else 0)
        if state == self._material_state:
            return
        self._material_state = state
        glUniform1i(self._uniforms["alpha_func"], state[0])
        glUniform1f(self._uniforms["alpha_threshold"], state[1])
        glUniform1i(self._uniforms["textured"], state[2])
        glUniform1f(self._uniforms["emissive"], state[3])
        glUniform1i(self._uniforms["night"], state[4])


class SC4ShadowProgram(_InstancedProgram):
    """Alpha-masked shadow decal caster with the draw interface of SC4LightingProgram."""

    def __init__(self):
        super().__init__(SHADOW_VERTEX_SHADER, SHADOW_FRAGMENT_SHADER, ("uv_bounds",))
        self._texture_initialized = False
        self._uv_bounds_state = None

    def _use(self):
        super()._use()
        if not self._texture_initialized:
            self._texture_initialized = True
            glUniform1i(self._uniforms["texture"], 0)

    def bind(self, lighting_state, mvp, normal_matrix=None):
        self._use()
        self._set_instanced(0)
        self._upload_matrix(mvp)

    def bind_instanced(self, lighting_state, mvps, normal_matrices=None):
        if not 0 < len(mvps) <= MAX_S3D_INSTANCES:
            raise ValueError(f"shadow instance batch must contain 1..{MAX_S3D_INSTANCES} transforms")
        self._use()
        self._set_instanced(1)
        self._upload_instances(mvps)

    def set_material(self, alpha_func=7, alpha_threshold=0.0, textured=True, emissive=False, night=False):
        state = (int(alpha_func), float(alpha_threshold), 1 if textured else 0)
        if state == self._material_state:
            return
        self._material_state = state
        glUniform1i(self._uniforms["alpha_func"], state[0])
        glUniform1f(self._uniforms["alpha_threshold"], state[1])
        glUniform1i(self._uniforms["textured"], state[2])

    def set_uv_bounds(self, bounds):
        state = tuple(float(v) for v in bounds[:4])
        if state != self._uv_bounds_state:
            self._uv_bounds_state = state
            glUniform4f(self._uniforms["uv_bounds"], *state)


def approximate_model_light(lighting_state):
    """CPU counterpart of the shader's model_light()."""

    def clamp(value):
        return min(max(value, 0.0), 1.0)

    if lighting_state.get("use_environment_map"):
        base = [clamp(float(c)) for c in lighting_state.get("environment_color", (1.0, 1.0, 1.0))]
    else:
        normal = _normalize(lighting_state["terrain_normal"])
        sun, sky = (max(sum(a * b for a, b in zip(normal, _normalize(lighting_state[key]))), 0.0)
                    for key in ("sun_dir", "sky_dir"))
        base = [clamp(a + sun * s + sky * k) for a, s, k in zip(
            *(lighting_state[key] for key in ("ambient_color", "sun_color", "sky_color")))]
    mix = 1.0 - float(lighting_state["terrain_shadow_amount"])
    return tuple(clamp((c + (1.0 - c) * mix) * g) for c, g in zip(base, lighting_state["global_color"]))
