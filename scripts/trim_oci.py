import pathlib
import re
import oci

KEEP_SERVICES = {"core", "identity", "work_requests"}


def main() -> None:
    oci_dir = pathlib.Path(oci.__file__).resolve().parent
    init_file = oci_dir / "__init__.py"

    # 识别所有无关的 OCI 云服务子包（带 models 目录且不在保留列表中）
    drop = {
        p.name
        for p in oci_dir.iterdir()
        if p.is_dir() and (p / "models").is_dir() and p.name not in KEEP_SERVICES
    }

    lines = init_file.read_text(encoding="utf-8").splitlines(keepends=True)
    new_lines = []
    for line in lines:
        m = re.match(r"^\s*from\s+\.\s+import\s+([A-Za-z0-9_]+)\s*$", line)
        if m and m.group(1) in drop:
            continue
        m_all = re.match(r"""^\s*['"]([A-Za-z0-9_]+)['"]\s*,?\s*$""", line)
        if m_all and m_all.group(1) in drop:
            continue
        new_lines.append(line)

    # 先 unlink 断开 uv 全局缓存硬链接，避免影响其他项目
    init_file.unlink()
    init_file.write_text("".join(new_lines), encoding="utf-8")
    print(f"已裁剪 {len(drop)} 个无关 OCI 服务模块，保留：{', '.join(sorted(KEEP_SERVICES))}")


if __name__ == "__main__":
    main()
