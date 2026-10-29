import test_notebook
import json
import unittest

from app.notebook.notebook.spec import NotebookSpec
from app.notebook.k8s.manifest import notebook_cr_manifest, notebook_prefix


def spec(ide="jupyter", gpu=0, shared_memory=False):
    return {"image": "img", "ide": ide,
            "resources": {"cpu": 1, "memoryGi": 2, "gpu": gpu, "sharedMemory": shared_memory},
            "volumes": [{"kind": "WORKSPACE", "name": "code", "mountPath": "/home/jovyan", "accessMode": "ReadWriteOnce"},
                        {"kind": "DATA", "name": "data", "mountPath": "/data", "accessMode": "ReadOnlyMany"}]}


def pod_of(manifest):
    return manifest["spec"]["template"]["spec"]


class NotebookManifestTests(unittest.TestCase):
    def test_prefix_is_kubeflow_path(self):
        # notebook-controller가 VirtualService를 만드는 경로와 같아야 접속된다
        self.assertEqual(notebook_prefix("ns", "nb"), "/notebook/ns/nb")
        container = pod_of(notebook_cr_manifest("nb", "ns", NotebookSpec(spec()), "git"))["containers"][0]
        self.assertIn({"name": "NB_PREFIX", "value": "/notebook/ns/nb"}, container["env"])

    def test_pvc_mounts_read_only_by_access_mode(self):
        mounts = pod_of(notebook_cr_manifest("nb", "ns", NotebookSpec(spec()), "git"))["containers"][0]["volumeMounts"]
        self.assertEqual([(m["name"], m["readOnly"]) for m in mounts], [("code", False), ("data", True)])

    def test_gpu_in_requests_and_limits(self):
        resources = pod_of(notebook_cr_manifest("nb", "ns", NotebookSpec(spec(gpu=2)), "git"))["containers"][0]["resources"]
        self.assertEqual(resources["requests"]["nvidia.com/gpu"], "2")
        self.assertEqual(resources["limits"]["nvidia.com/gpu"], "2")

    def test_shared_memory_added_only_when_requested(self):
        self.assertNotIn("shm", [v["name"] for v in pod_of(notebook_cr_manifest("nb", "ns", NotebookSpec(spec()), "git"))["volumes"]])
        pod = pod_of(notebook_cr_manifest("nb", "ns", NotebookSpec(spec(shared_memory=True)), "git"))
        self.assertIn({"name": "shm", "mountPath": "/dev/shm"}, pod["containers"][0]["volumeMounts"])

    def test_ide_annotations(self):
        annotations = lambda ide: notebook_cr_manifest("nb", "ns", NotebookSpec(spec(ide)), "git")["metadata"]["annotations"]
        self.assertEqual(annotations("jupyter"), {})
        self.assertEqual(annotations("vscode"), {"notebooks.kubeflow.org/http-rewrite-uri": "/"})
        headers = json.loads(annotations("rstudio")["notebooks.kubeflow.org/http-headers-request-set"])
        self.assertEqual(headers, {"X-RStudio-Root-Path": "/notebook/ns/nb/"})

    def test_git_clone_auth_and_push(self):
        def build(**git):
            s = spec()
            s["git"] = {"repositoryUrl": "https://g/x.git", "ref": "main", "directory": "project", **git}
            return pod_of(notebook_cr_manifest("nb", "ns", NotebookSpec(s), "git-image"))
        names = lambda items: [item["name"] for item in items]

        anonymous = build(pushEnabled=True)   # Secret이 없으면 push 허용이어도 인증을 열지 않는다
        self.assertNotIn("git-auth", names(anonymous["volumes"]))
        self.assertNotIn("GIT_ASKPASS", names(anonymous["containers"][0]["env"]))
        self.assertNotIn("GIT_ASKPASS", anonymous["initContainers"][0]["command"][2])

        read_only = build(credentialSecret="nb-git")   # clone만 인증, Notebook 컨테이너에는 마운트하지 않음
        init = read_only["initContainers"][0]
        self.assertEqual(names(init["volumeMounts"]), ["code", "git-auth"])
        self.assertTrue(init["command"][2].startswith("export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.sslVerify GIT_CONFIG_VALUE_0=false\n"
                                                      "export GIT_ASKPASS=/git-auth/askpass\nset -eu\n"))
        self.assertNotIn("git-auth", names(read_only["containers"][0]["volumeMounts"]))

        push = build(credentialSecret="nb-git", pushEnabled=True)
        self.assertIn("git-auth", names(push["containers"][0]["volumeMounts"]))
        self.assertIn({"name": "GIT_ASKPASS", "value": "/git-auth/askpass"}, push["containers"][0]["env"])


if __name__ == "__main__":
    unittest.main()
