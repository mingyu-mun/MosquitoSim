using UnityEngine;
using UnityEngine.Rendering;

namespace MosquitoSim
{
    /// <summary>
    /// 11/30: in a URP player build, GameObject.CreatePrimitive keeps the built-in default material, whose shader
    /// is not in the build, so runtime primitives (floor, walls, ceiling, obstacles, net, cues) render magenta.
    /// The Editor hides this. The Linux server's planner images showed furniture and the human floating on magenta,
    /// with no room at all. Give such primitives URP Lit, which the furniture materials already pull into the build.
    /// </summary>
    public static class PrimitiveMaterial
    {
        static Shader s_Lit;
        static bool s_Looked;

        public static GameObject Create(PrimitiveType type)
        {
            var go = GameObject.CreatePrimitive(type);
            Fix(go);
            return go;
        }

        public static void Fix(GameObject go)
        {
            if (GraphicsSettings.currentRenderPipeline == null) return; // built-in pipeline: the default is fine
            if (!s_Looked)
            {
                s_Lit = Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Universal Render Pipeline/Simple Lit");
                s_Looked = true;
                if (s_Lit == null) Debug.LogWarning("PrimitiveMaterial: no URP Lit shader in the build; primitives stay magenta");
            }
            var r = go.GetComponent<Renderer>();
            if (s_Lit != null && r != null) r.sharedMaterial = new Material(s_Lit);
        }
    }
}
