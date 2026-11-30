import ast
import importlib.util
import pathlib
import shutil
import sys

KEEP_SERVICES = {"core", "identity", "work_requests", "dns", "object_storage"}


class OciInitTrimmer(ast.NodeTransformer):
    def __init__(self, drop: set[str]):
        self.drop = drop

    def visit_Import(self, node: ast.Import):
        kept = [
            alias
            for alias in node.names
            if not (alias.name.startswith("oci.") and alias.name.split(".")[1] in self.drop)
        ]
        if not kept:
            return None
        node.names = kept
        return node

    def visit_ImportFrom(self, node: ast.ImportFrom):
        # 移除 `from .unused_service import ...`
        if node.level == 1 and node.module:
            if node.module.split(".")[0] in self.drop:
                return None

        # 过滤单行或多行括号形式的 `from . import (a, b, c)`
        if node.level == 1 and node.module is None:
            kept = [alias for alias in node.names if alias.name not in self.drop]
            if not kept:
                return None
            node.names = kept
        return node

    def visit_Assign(self, node: ast.Assign):
        # 过滤 `__all__ = [...]`
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "__all__":
                if isinstance(node.value, (ast.List, ast.Tuple)):
                    node.value.elts = [
                        elt
                        for elt in node.value.elts
                        if not (
                            isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                            and elt.value in self.drop
                        )
                    ]
        return node


def main() -> None:
    # 使用 find_spec 定位路径，避免裁剪前先触发一次完整 import oci
    spec = importlib.util.find_spec("oci")
    if not spec or not spec.submodule_search_locations:
        raise RuntimeError("Cannot locate installed 'oci' package.")

    oci_dir = pathlib.Path(spec.submodule_search_locations[0]).resolve()
    init_file = oci_dir / "__init__.py"

    drop = {
        p.name
        for p in oci_dir.iterdir()
        if p.is_dir() and (p / "models").is_dir() and p.name not in KEEP_SERVICES
    }

    tree = ast.parse(init_file.read_text(encoding="utf-8"))
    tree = OciInitTrimmer(drop).visit(tree)
    ast.fix_missing_locations(tree)
    new_source = ast.unparse(tree) + "\n"

    # 先 unlink 断开 uv 全局缓存硬链接，避免污染其他项目
    init_file.unlink()
    init_file.write_text(new_source, encoding="utf-8")

    # 物理删除无关服务子目录与旧字节码缓存，确保 Nuitka 不可能再扫描到它们
    removed_dirs = 0
    for name in sorted(drop):
        target = oci_dir / name
        if target.is_dir():
            shutil.rmtree(target)
            removed_dirs += 1

    pycache = oci_dir / "__pycache__"
    if pycache.is_dir():
        shutil.rmtree(pycache)

    # 即时导入校验：确认真正只加载了保留模块
    import oci  # noqa: PLC0415

    if hasattr(oci, "announcements_service") or hasattr(oci, "database"):
        raise RuntimeError("OCI trim verification failed: unused services are still imported!")

    oci_modules = [m for m in sys.modules if m == "oci" or m.startswith("oci.")]
    print(
        f"Trimmed {removed_dirs} unused OCI service dirs; "
        f"kept: {', '.join(sorted(KEEP_SERVICES))}; "
        f"loaded oci modules: {len(oci_modules)}"
    )


if __name__ == "__main__":
    main()
