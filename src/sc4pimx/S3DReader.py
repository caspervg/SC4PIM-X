"""S3D model parser and instanced core-profile drawing."""
import ctypes
import logging
import struct
import time

import numpy as np
from OpenGL.GL import (
    GL_ALWAYS, GL_BACK, GL_BLEND, GL_CCW, GL_CULL_FACE, GL_CW, GL_DEPTH_TEST, GL_DST_COLOR, GL_EQUAL, GL_FALSE,
    GL_GEQUAL, GL_GREATER, GL_LEQUAL, GL_LESS, GL_NEVER, GL_NOTEQUAL, GL_ONE, GL_ONE_MINUS_DST_COLOR,
    GL_ONE_MINUS_SRC_ALPHA, GL_ONE_MINUS_SRC_COLOR, GL_SAMPLE_ALPHA_TO_COVERAGE, GL_SRC_ALPHA, GL_SRC_COLOR,
    GL_TRIANGLE_FAN, GL_TRIANGLE_STRIP, GL_TRIANGLES, GL_TRUE, GL_UNSIGNED_SHORT, GL_ZERO, glBindSampler,
    glBindVertexArray, glBlendFunc, glCullFace, glDepthFunc, glDepthMask, glDisable, glDrawElementsInstanced,
    glEnable, glFrontFace,
)

from .S3DShaders import MAX_S3D_INSTANCES
from .SC4Constants import FSH_TYPE, NETWORK_FSH_GROUP, NETWORK_S3D_GROUP

logger = logging.getLogger(__name__)

# Some published models have stray bytes or wrong chunk lengths: skip up to this far to the next chunk tag.
_RESYNC_LIMIT = 4096
_SHADOW_QUAD_NORMALS = np.zeros((4, 3), dtype=np.float32)
_SHADOW_QUAD_INDICES = np.asarray((0, 1, 2, 0, 2, 3), dtype=np.uint16)
_SHADOW_DECAL_CACHE_LIMIT = 64
# Night textures sit at instance + 0x8000.
_NIGHT_OFFSET = 0x8000
# vertex format -> (position, colour, uv set counts)
_VERTEX_FORMATS = {1: (1, 1, 0), 2: (1, 0, 1), 3: (1, 0, 2), 10: (1, 1, 1), 11: (1, 1, 2)}
_FUNC_TABLE = (GL_NEVER, GL_LESS, GL_EQUAL, GL_LEQUAL, GL_GREATER, GL_NOTEQUAL, GL_GEQUAL, GL_ALWAYS)
_BLEND_TABLE = (GL_ZERO, GL_ONE, GL_SRC_COLOR, GL_ONE_MINUS_SRC_COLOR, GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA,
                GL_ZERO, GL_ZERO, GL_DST_COLOR, GL_ONE_MINUS_DST_COLOR)
_MESH_ATTRIBUTES = ("vertexBuffers", "matBlocks", "primBlocks", "IndexBlocks", "anims")


def _faces(index_buffer, prim_block):
    """Yield (prim type, (n, 3 or 4) index array) for the triangle, strip and quad primitives."""
    data, total = index_buffer
    for kind, first, length in prim_block:
        if kind not in (0, 1, 2) or length < 3 or first + length > total:
            continue
        indices = np.frombuffer(data, dtype=np.uint16, count=length, offset=first * 2)
        if kind == 1:
            yield kind, np.column_stack((indices[:-2], indices[1:-1], indices[2:]))
        else:
            size = 3 if kind == 0 else 4
            yield kind, indices[:length // size * size].reshape(-1, size)


def _connected_primitive_components(num_positions, index_buffer, prim_block):
    """Vertex index lists of the disconnected primitive islands."""
    parent = {}

    def find(index):
        parent.setdefault(index, index)
        while parent[index] != index:
            parent[index] = index = parent[parent[index]]
        return index

    for _kind, faces in _faces(index_buffer, prim_block):
        for face in faces.tolist():
            face = [index for index in face if index < num_positions]
            if len(set(face)) < 3:
                continue
            root = find(face[0])
            for index in face[1:]:
                other = find(index)
                if root != other:
                    parent[other] = root
    components = {}
    for index in parent:
        components.setdefault(find(index), []).append(index)
    return sorted(components.values(), key=min)


def project_shadow_decal(positions, uvs, direction, plane_y=0.0):
    """SC4's alpha-texture shadow projector.

    Project the vertices along the light onto y = plane_y, fit one affine (x, z) -> uv map, and return
    (quad_positions, quad_uvs, (u0, v0, u1, v1)) over the bounding rectangle, or None when degenerate.
    """
    positions = np.asarray(positions, dtype=np.float64)
    uvs = np.asarray(uvs, dtype=np.float64)
    direction = np.asarray(direction, dtype=np.float64)
    if (positions.ndim != 2 or positions.shape[1] != 3 or uvs.shape != (len(positions), 2) or len(positions) < 3
            or direction.shape != (3,) or not all(np.all(np.isfinite(a)) for a in (positions, uvs, direction))
            or abs(direction[1]) < 1.0e-6):
        return None
    projected = positions + ((float(plane_y) - positions[:, 1]) / direction[1])[:, None] * direction
    flat = projected[:, (0, 2)]
    try:
        fit, _, rank, _ = np.linalg.lstsq(np.column_stack((flat, np.ones(len(flat)))), uvs, rcond=None)
    except np.linalg.LinAlgError:
        return None
    if rank < 3 or not np.all(np.isfinite(fit)):
        return None
    (x0, z0), (x1, z1) = flat.min(axis=0).tolist(), flat.max(axis=0).tolist()
    if x1 - x0 < 1.0e-6 or z1 - z0 < 1.0e-6:
        return None
    quad = np.asarray(((x0, plane_y, z0), (x1, plane_y, z0), (x1, plane_y, z1), (x0, plane_y, z1)), dtype=np.float32)
    quad_uvs = np.asarray(np.column_stack((quad[:, (0, 2)], np.ones(4, dtype=np.float32))) @ fit, dtype=np.float32)
    return quad, quad_uvs, (*uvs.min(axis=0).tolist(), *uvs.max(axis=0).tolist())


def project_indexed_shadow_decals(positions, uvs, index_buffer, prim_block, direction, plane_y=0.0, *,
                                  components=None):
    """One decal per disconnected primitive island."""
    positions, uvs = np.asarray(positions), np.asarray(uvs)
    if components is None:
        components = _connected_primitive_components(len(positions), index_buffer, prim_block)
    decals = (project_shadow_decal(positions[i], uvs[i], direction, plane_y) for i in components)
    return [decal for decal in decals if decal is not None]


def material_casts_shadow(material):
    """False for additive glows; alpha-blended silhouettes still cast."""
    if not material.get("flags", 0) & 16:
        return True
    return material.get("dstBlend") == 5 and material.get("srcBlend") in (1, 4)


class S3DParseError(OSError):
    pass


class S3D:
    def __init__(self, entry):
        self.entry = entry
        if entry is not None:
            self.tgi = entry.tgi

    def _describe(self):
        tgi = getattr(self, "tgi", None)
        return "0x%08X-0x%08X-0x%08X" % tgi if tgi else "<unknown>"

    def _seek_chunk(self, buffer, tag):
        if buffer[:4] == tag:
            return buffer
        offset = buffer.find(tag)
        if offset < 0 or offset > _RESYNC_LIMIT:
            raise S3DParseError("S3D %s: expected %s chunk, got %r"
                                % (self._describe(), tag.decode("ascii"), bytes(buffer[:4])))
        logger.warning("S3D %s: skipped %d junk bytes before %s chunk",
                       self._describe(), offset, tag.decode("ascii"))
        return buffer[offset:]

    def _set_empty(self):
        for attr in _MESH_ATTRIBUTES[:-1]:
            setattr(self, attr, [])
        self.anims = {"frameCount": 1, "frameRate": 0, "animMode": 1, "animatedMeshes": []}
        self._normal_cache = {}
        self.minx = self.maxx = self.miny = self.maxy = self.minz = self.maxz = 0.0
        self.bboxX = self.bboxY = self.bboxZ = 0.0
        self.currentFrame = 0
        self._lastFrameTime = None

    def ReadFile(self):
        """Parse the entry once; an unreadable model becomes an empty mesh."""
        if hasattr(self, "vertexBuffers") or self.entry is None:
            return
        entry = self.entry
        entry.read_file(None, True, True)
        try:
            self._parse(entry.content)
        except (S3DParseError, struct.error, ValueError, IndexError) as exc:
            logger.error("Unreadable S3D %s in %s: %s", self._describe(), entry.fileName, exc)
            self._set_empty()
        finally:
            entry.content = None
            entry.rawContent = None

    def _parse(self, buffer):
        if buffer[:4] != b"3DMD":
            raise S3DParseError("S3D %s: expected 3DMD header, got %r" % (self._describe(), bytes(buffer[:4])))
        struct.unpack("<I", buffer[4:8])
        buffer = buffer[8:]
        start = None
        for tag, reader in ((b"HEAD", self.ReadHead), (b"VERT", self.ReadVert), (b"INDX", self.ReadIndx),
                            (b"PRIM", self.ReadPrim), (b"MATS", self.ReadMats), (b"ANIM", self.ReadAnim)):
            if buffer[:4] != tag and start is not None and start.find(tag) > 0:
                # The previous chunk was malformed and consumed past this tag.
                logger.warning("S3D %s: rewinding to recover the %s chunk", self._describe(), tag.decode("ascii"))
                buffer = start
            start = buffer
            try:
                buffer = reader(buffer)
            except (struct.error, ValueError, IndexError) as exc:
                # Without materials or animation the model can still be drawn.
                if tag not in (b"MATS", b"ANIM"):
                    raise
                logger.warning("S3D %s: truncated %s chunk (%s)", self._describe(), tag.decode("ascii"), exc)
                buffer = b""
        if not hasattr(self, "anims"):
            self.anims = {"frameCount": 1, "frameRate": 0, "animMode": 1, "animatedMeshes": []}
        self.bboxX = self.maxx - self.minx
        self.bboxY = self.maxy - self.miny
        self.bboxZ = self.maxz - self.minz
        self.currentFrame = 0
        self._lastFrameTime = None

    def _open_blocks(self, buffer, tag):
        """(buffer at the chunk, its block count) for a tag, length, count header."""
        buffer = self._seek_chunk(buffer, tag)
        return buffer, struct.unpack_from("<4xII", buffer)[1]

    def ReadHead(self, buffer):
        buffer = self._seek_chunk(buffer, b"HEAD")
        _, self.majorRevision, self.minorRevision = struct.unpack_from("<4xIHH", buffer)
        return buffer[12:]

    def ReadVert(self, buffer):
        buffer, blocks = self._open_blocks(buffer, b"VERT")
        pos, layout, bounds = 12, None, []
        self.vertexBuffers = []
        for _ in range(blocks):
            _, count = struct.unpack_from("<HH", buffer, pos)
            flexible = self.minorRevision >= 4
            vertex_format = struct.unpack_from("<I" if flexible else "<H2x", buffer, pos + 4)[0]
            if flexible and vertex_format & 0x80000000:
                layout = (vertex_format & 3, (vertex_format & 384) >> 8, (vertex_format & 49152) >> 14)
            else:
                layout = _VERTEX_FORMATS.get(vertex_format, layout)
            if layout is None:
                raise S3DParseError("S3D %s: unknown vertex format %r" % (self._describe(), vertex_format))
            coords, colours, uv_sets = layout
            stride = 12 * coords + 4 * colours + 8 * uv_sets
            pos += 8
            raw = np.frombuffer(buffer[pos:pos + count * stride], dtype=np.uint8).reshape(count, stride)
            pos += count * stride
            positions = np.ascontiguousarray(raw[:, 0:12]).view("<f4").reshape(count, 3)
            offset = 12 * coords
            colors = None
            if colours:
                colors = np.ascontiguousarray(raw[:, offset:offset + colours * 4])
                offset += colours * 4
            if uv_sets:
                uvs = np.ascontiguousarray(raw[:, offset:offset + 8]).view("<f4").reshape(count, 2)
            else:
                uvs = np.zeros((count, 2), dtype=np.float32)
            if count:
                bounds += [positions.min(axis=0), positions.max(axis=0)]
            self.vertexBuffers.append({"positions": np.ascontiguousarray(positions, dtype=np.float32),
                                       "uvs": np.ascontiguousarray(uvs, dtype=np.float32), "colors": colors})
        low = high = (0.0, 0.0, 0.0)
        if bounds:
            low, high = np.min(bounds, axis=0).tolist(), np.max(bounds, axis=0).tolist()
        self.minx, self.miny, self.minz = low
        self.maxx, self.maxy, self.maxz = high
        self._normal_cache = {}
        return buffer[pos:]

    def ReadIndx(self, buffer):
        buffer, blocks = self._open_blocks(buffer, b"INDX")
        pos = 12
        self.IndexBlocks = []  # (uint16 index bytes, index count)
        for _ in range(blocks):
            count = struct.unpack_from("<4xH", buffer, pos)[0]
            pos += 6
            self.IndexBlocks.append((np.frombuffer(buffer, "<u2", count, pos).tobytes(), count))
            pos += count * 2
        return buffer[pos:]

    def ReadPrim(self, buffer):
        buffer, blocks = self._open_blocks(buffer, b"PRIM")
        pos = 12
        self.primBlocks = []  # lists of (type, first index, index count)
        for _ in range(blocks):
            count = struct.unpack_from("<H", buffer, pos)[0]
            pos += 2
            self.primBlocks.append([struct.unpack_from("<III", buffer, pos + i * 12) for i in range(count)])
            pos += count * 12
        return buffer[pos:]

    def ReadMats(self, buffer):
        buffer, blocks = self._open_blocks(buffer, b"MATS")
        pos = 12
        self.matBlocks = []
        for _ in range(blocks):
            flags, alpha, depth, source, target, threshold, _, _, count = struct.unpack_from(
                "<IBBBBHIBB", buffer, pos)
            pos += 16
            textures = []
            for _ in range(count):
                texture_id, wrap_s, wrap_t = struct.unpack_from("<IBB", buffer, pos)
                pos += 6
                mag = minify = 0
                if self.minorRevision == 5:
                    mag, minify = struct.unpack_from("<BB", buffer, pos)
                    pos += 2
                name_length = struct.unpack_from("<4xB", buffer, pos)[0]
                pos += 5 + name_length
                textures.append({"magFilter": mag, "minFilter": minify, "textureID": texture_id,
                                 "wrapS": wrap_s, "wrapT": wrap_t})
            self.matBlocks.append({"flags": flags, "alphaFunc": alpha, "depthFunc": depth, "srcBlend": source,
                                   "dstBlend": target, "alphaThreshold": float(threshold) / 65535,
                                   "textures": textures})
        return buffer[pos:]

    def ReadAnim(self, buffer):
        buffer = self._seek_chunk(buffer, b"ANIM")
        _, frame_count, frame_rate, mode, _, _, mesh_count = struct.unpack_from("<4xIHHHIfH", buffer)
        pos = 24
        meshes = []
        # animMode: 1 loop, 2 ping-pong, 3 one-shot
        self.anims = {"frameCount": frame_count, "frameRate": frame_rate, "animMode": mode, "animatedMeshes": meshes}
        for _ in range(mesh_count):
            name_length = struct.unpack_from("<Bx", buffer, pos)[0]
            name = buffer[pos + 2:pos + 2 + name_length - 1]
            pos += 2 + name_length
            frames = []
            for _ in range(frame_count):
                values = struct.unpack_from("<HHHH", buffer, pos)
                frames.append(dict(zip(("vertBlock", "indexBlock", "primBlock", "matsBlock"), values)))
                pos += 8
            meshes.append({"name": name, "frames": frames})
        return buffer[pos:]

    def draw(self, s3DTexturesHolder, shader_program, lighting_state, mvp, normal_matrix, shadow=False,
             shadow_projection=None, frame_time=None, mirrored=False):
        return self.draw_instanced(s3DTexturesHolder, shader_program, lighting_state, [mvp], [normal_matrix],
                                   shadow=shadow, shadow_projection=shadow_projection, frame_time=frame_time,
                                   mirrored=mirrored)

    def _advance_frame(self, holder, frame_count, frame_time):
        """Advance by elapsed time at the model's frame rate, not once per draw."""
        if frame_count > 1:
            interval = 1.0 / (self.anims.get("frameRate") or 10)
            now = time.monotonic() if frame_time is None else frame_time
            if self._lastFrameTime is None:
                self._lastFrameTime = now
            steps = int((now - self._lastFrameTime) / interval)
            if steps > 0:
                self._lastFrameTime += steps * interval
                # Always loop: the animMode encoding is unconfirmed.
                self.currentFrame = (self.currentFrame + steps) % frame_count
            holder.glCanvas.request_animation(max(1, int(interval * 1000)))
        if self.currentFrame >= frame_count:
            self.currentFrame = 0

    def _ordered_meshes(self, meshes, frame_count):
        """(index, mesh) pairs, opaque before framebuffer-blended so that depth is established first."""

        def blended(item):
            try:
                frame = item[1]["frames"][self.currentFrame if frame_count > 1 else 0]
                return 1 if self.matBlocks[frame["matsBlock"]]["flags"] & 16 else 0
            except (IndexError, KeyError):
                return 0

        if frame_count > 1:
            return sorted(enumerate(meshes), key=blended)
        ordered = getattr(self, "_sorted_meshes_cache", None)
        if ordered is None:
            ordered = self._sorted_meshes_cache = tuple(sorted(enumerate(meshes), key=blended))
        return ordered

    def _bind_texture(self, holder, index, frame, textures):
        keys = getattr(self, "mesh_tex_keys", None) or {}
        if isinstance(keys, dict):
            key = keys.get((index, frame["matsBlock"]))
        else:
            key = keys[index] if index < len(keys) else None
        info = textures[0] if textures else {}
        if key is None and textures and hasattr(self, "tgi2search"):
            key = (self.tgi2search[1], info["textureID"])
        if key is None:
            return False
        return bool(holder.SetCurrentTex(key, min_filter=info.get("minFilter"), mag_filter=info.get("magFilter"),
                                         wrap_s=info.get("wrapS"), wrap_t=info.get("wrapT")))

    def draw_instanced(self, s3DTexturesHolder, shader_program, lighting_state, mvps, normal_matrices=None,
                       shadow=False, shadow_projection=None, frame_time=None, keep_bound=False, mirrored=False):
        instances = len(mvps)
        if (instances == 0 or instances > MAX_S3D_INSTANCES
                or (normal_matrices is not None and len(normal_matrices) != instances)):
            raise ValueError(f"S3D instance batch must contain 1..{MAX_S3D_INSTANCES} matching transforms")
        if self.entry is None:
            return
        try:
            meshes = self.anims["animatedMeshes"]
        except Exception:
            return
        frame_count = max(1, self.anims.get("frameCount", 1))
        self._advance_frame(s3DTexturesHolder, frame_count, frame_time)
        shader_program.bind_instanced(lighting_state, mvps, normal_matrices)
        ordered = self._ordered_meshes(meshes, frame_count)
        buffers = s3DTexturesHolder.get_mesh_buffers(self) if ordered else None
        if shadow:
            if shadow_projection is None:
                if not keep_bound:
                    shader_program.unbind()
                return
            glDisable(GL_SAMPLE_ALPHA_TO_COVERAGE)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDepthMask(GL_FALSE)
            glDisable(GL_CULL_FACE)
            glDisable(GL_BLEND)

        for index, mesh in ordered:
            frame = mesh["frames"][self.currentFrame]
            try:
                vertices = self.vertexBuffers[frame["vertBlock"]]
                indices = self.IndexBlocks[frame["indexBlock"]]
                prims = self.primBlocks[frame["primBlock"]]
                material = self.matBlocks[frame["matsBlock"]]
            except IndexError:
                continue
            textured = self._bind_texture(s3DTexturesHolder, index, frame, material.get("textures") or [])
            flags = material["flags"]
            # An untextured caster (texture still loading) would shadow its whole receiver quad.
            if shadow and (not textured or not material_casts_shadow(material)):
                continue
            alpha_func = material["alphaFunc"] if flags & 1 else 7
            threshold = material["alphaThreshold"]
            if shadow and flags & 17 == 16:
                # Blending has no alpha test, but the transparent background must not cast.
                alpha_func, threshold = 4, 1.0 / 255.0
            if not shadow:
                (glEnable if flags & 1 else glDisable)(GL_SAMPLE_ALPHA_TO_COVERAGE)
            # Blended materials are self-lit glows, drawn unlit so that night does not dim them.
            shader_program.set_material(alpha_func=alpha_func, alpha_threshold=threshold, textured=textured,
                                        emissive=bool(flags & 16),
                                        night=textured and s3DTexturesHolder.current_night)
            if shadow:
                self._draw_shadow(buffers, shader_program, frame, vertices, indices, prims, shadow_projection,
                                  instances)
                continue
            self._apply_material(material, mirrored)
            normals = self._normal_buffer(frame, vertices, indices, prims)
            key = (frame["vertBlock"], frame["indexBlock"], frame["primBlock"])
            glBindVertexArray(buffers.mesh_vao((key[0], key, key[1]), vertices["positions"], normals,
                                               vertices["uvs"], indices[0]))
            self._draw_primitives(prims, indices[1], instances)

        if ordered:
            glBindVertexArray(0)
            glBindSampler(0, 0)
        if not shadow:
            glDisable(GL_SAMPLE_ALPHA_TO_COVERAGE)
            glDepthMask(GL_TRUE)
        if not keep_bound:
            shader_program.unbind()

    @staticmethod
    def _apply_material(material, mirrored):
        # flag bits: 1 alpha test, 2 depth test, 4 backface culling, 16 framebuffer blending
        flags = material["flags"]
        if flags & 2:
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(_FUNC_TABLE[material["depthFunc"]])
        else:
            glDisable(GL_DEPTH_TEST)
        if flags & 4:
            glEnable(GL_CULL_FACE)
            glCullFace(GL_BACK)
            glFrontFace(GL_CW if mirrored else GL_CCW)
        else:
            glDisable(GL_CULL_FACE)
        if not flags & 16:
            glDisable(GL_BLEND)
            glDepthMask(GL_TRUE)
            return
        glEnable(GL_BLEND)
        glDepthMask(GL_FALSE)
        try:
            glBlendFunc(_BLEND_TABLE[material["srcBlend"]], _BLEND_TABLE[material["dstBlend"]])
        except Exception:
            logger.exception("Invalid S3D blend mode srcBlend=%r dstBlend=%r",
                             material["srcBlend"], material["dstBlend"])
            raise

    def _draw_primitives(self, prims, total, instances):
        def elements(mode, count, first):
            glDrawElementsInstanced(mode, count, GL_UNSIGNED_SHORT, ctypes.c_void_p(first * 2), instances)

        for kind, first, length in prims:
            if length == 0 or first + length > total:
                continue
            if kind == 0:
                elements(GL_TRIANGLES, length, first)
            elif kind == 1:
                elements(GL_TRIANGLE_STRIP, length, first)
            elif kind == 2:  # core profile has no quads
                for quad in range(first, first + length - 3, 4):
                    elements(GL_TRIANGLE_FAN, 4, quad)
            else:
                logger.debug("S3D PRIM type %d not supported (first=%d length=%d) tgi=%r",
                             kind, first, length, getattr(self, "tgi", None))

    def _draw_shadow(self, buffers, shader_program, frame, vertices, indices, prims, projection, instances):
        direction, plane_y = projection
        projection_key = tuple(round(float(v), 6) for v in (direction[0], direction[1], direction[2], plane_y))
        block = (frame["vertBlock"], frame["indexBlock"], frame["primBlock"])
        decals = self._cached_shadow_decals(block, vertices, indices, prims, direction, plane_y, projection_key)
        for component, (positions, uvs, bounds) in enumerate(decals):
            shader_program.set_uv_bounds(bounds)
            key = ("shadow-decal", *block, component, projection_key)
            glBindVertexArray(buffers.mesh_vao(key, positions, _SHADOW_QUAD_NORMALS, uvs, _SHADOW_QUAD_INDICES))
            glDrawElementsInstanced(GL_TRIANGLES, 6, GL_UNSIGNED_SHORT, ctypes.c_void_p(0), instances)

    def _cached_shadow_decals(self, block, vertices, indices, prims, direction, plane_y, projection_key):
        cache = self.__dict__.setdefault("_shadow_decal_cache", {})
        key = (*block, projection_key)
        if key in cache:
            return cache[key]
        islands = self.__dict__.setdefault("_shadow_component_cache", {})
        if block not in islands:
            islands[block] = _connected_primitive_components(len(vertices["positions"]), indices, prims)
        decals = project_indexed_shadow_decals(vertices["positions"], vertices["uvs"], indices, prims, direction,
                                               plane_y, components=islands[block])
        if len(cache) >= _SHADOW_DECAL_CACHE_LIMIT:
            cache.clear()
        cache[key] = decals
        return decals

    def _normal_buffer(self, frame_info, vertex_buffer, index_buffer, prim_block):
        """Smooth per-vertex normals; (0, 1, 0) where undefined."""
        key = (frame_info["vertBlock"], frame_info["indexBlock"], frame_info["primBlock"])
        cached = self._normal_cache.get(key)
        if cached is not None:
            return cached
        positions = vertex_buffer["positions"]
        normals = np.zeros_like(positions, dtype=np.float32)
        for kind, faces in _faces(index_buffer, prim_block):
            if kind == 1:
                faces[1::2, :2] = faces[1::2, 1::-1].copy()  # keep the winding of odd strip triangles
            elif kind == 2:
                faces = np.vstack((faces[:, (0, 1, 2)], faces[:, (0, 2, 3)]))
            corners = positions[faces]
            cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
            for corner in range(3):
                np.add.at(normals, faces[:, corner], cross)
        lengths = np.linalg.norm(normals, axis=1)
        flat = lengths <= 1.0e-6
        normals[~flat] /= lengths[~flat][:, np.newaxis]
        normals[flat] = (0.0, 1.0, 0.0)
        normals = self._normal_cache[key] = np.ascontiguousarray(normals, dtype=np.float32)
        return normals

    def _drop_arrays(self):
        for attr in _MESH_ATTRIBUTES:
            if hasattr(self, attr):
                delattr(self, attr)

    def FreeMeshOnly(self, s3DTexturesHolder):
        """Free the GL buffers and parsed arrays but keep the shared textures."""
        s3DTexturesHolder.drop_mesh_buffers(self)
        self._drop_arrays()

    def FreeAll(self, s3DTexturesHolder):
        self.free_3d(s3DTexturesHolder)
        self._drop_arrays()

    def free_3d(self, s3DTexturesHolder):
        s3DTexturesHolder.drop_mesh_buffers(self)
        s3DTexturesHolder.Free()

    def initialize(self, virtualDAT, viewer):
        """Make this the viewer's mesh."""
        if viewer.s3d_mesh == self:
            return
        if viewer.s3d_mesh is not None:
            viewer.s3d_mesh.free_3d(viewer.s3d_textures_holder)
        if self.entry is not None:
            self.LEInit(virtualDAT, viewer.s3d_textures_holder)
            viewer.s3d_mesh = self
        viewer.reinitialize()
        viewer.refresh(False)

    def LEInit(self, virtualDAT, s3DTexturesHolder):
        """Resolve and precache the textures, keyed per (mesh, material) as frames may switch material."""
        if self.entry is None:
            return
        self.ReadFile()
        self.mesh_tex_keys = {}
        precached = set()
        for index, mesh in enumerate(self.anims["animatedMeshes"]):
            for frame in mesh["frames"]:
                slot = (index, frame["matsBlock"])
                if slot in self.mesh_tex_keys:
                    continue
                try:
                    texture_id = self.matBlocks[frame["matsBlock"]]["textures"][0]["textureID"]
                except IndexError:
                    continue
                # Normally the S3D's own group; transit and Maxis-shared textures are in the network group.
                groups = [NETWORK_FSH_GROUP]
                if self.tgi[1] not in (NETWORK_S3D_GROUP, NETWORK_FSH_GROUP):
                    groups.insert(0, self.tgi[1])
                for group in groups:
                    day = virtualDAT.getEntry(FSH_TYPE, group, texture_id)
                    if day is not None:
                        break
                else:
                    group = groups[0]
                night = virtualDAT.getEntry(FSH_TYPE, group, texture_id + _NIGHT_OFFSET)
                key = self.mesh_tex_keys[slot] = (group, texture_id)
                self.tgi2search = (FSH_TYPE, group, texture_id)
                if key not in precached:
                    s3DTexturesHolder.PrecacheTex(key, day, night_entry=night)
                    precached.add(key)
