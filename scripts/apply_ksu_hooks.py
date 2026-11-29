import os
import re
import sys


def insert_before_first(text: str, anchor: str, block: str, label: str) -> str:
    if block.strip() in text:
        return text
    idx = text.find(anchor)
    if idx == -1:
        raise RuntimeError(f"Anchor not found for {label}: {anchor!r}")
    return text[:idx] + block + text[idx:]


def insert_after_once_in_scope(
    text: str, scope_anchor: str, line_anchor: str, block: str, label: str
) -> str:
    if block.strip() in text:
        return text
    sidx = text.find(scope_anchor)
    if sidx == -1:
        raise RuntimeError(f"Scope anchor not found for {label}: {scope_anchor!r}")
    lidx = text.find(line_anchor, sidx)
    if lidx == -1:
        raise RuntimeError(f"Line anchor not found after {scope_anchor!r} for {label}: {line_anchor!r}")
    end = lidx + len(line_anchor)
    return text[:end] + block + text[end:]


def insert_before_once_in_scope(
    text: str, scope_anchor: str, line_anchor: str, block: str, label: str
) -> str:
    if block.strip() in text:
        return text
    sidx = text.find(scope_anchor)
    if sidx == -1:
        raise RuntimeError(f"Scope anchor not found for {label}: {scope_anchor!r}")
    lidx = text.find(line_anchor, sidx)
    if lidx == -1:
        raise RuntimeError(f"Line anchor not found after {scope_anchor!r} for {label}: {line_anchor!r}")
    return text[:lidx] + block + text[lidx:]


def patch_file(path: str, transform) -> bool:
    with open(path, "r", encoding="utf-8") as f:
        orig = f.read()
    updated = transform(orig)
    if updated == orig:
        print(f"[OK] {path} (already patched)")
        return False
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(updated)
    print(f"[PATCHED] {path}")
    return True


def patch_reboot(text: str) -> str:
    decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd, void __user **arg);\n"
        "#endif\n\n"
    )
    hook = (
        "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);\n"
        "#endif\n"
    )
    text = insert_before_first(text, "SYSCALL_DEFINE4(reboot,", decl, "reboot decl")
    text = insert_after_once_in_scope(text, "SYSCALL_DEFINE4(reboot,", "int ret = 0;\n", hook, "reboot hook")
    return text


def patch_exec(text: str) -> str:
    decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_execveat(int *fd, struct filename **filename_ptr, void *argv, void *envp, int *flags);\n"
        "#endif\n\n"
    )
    hook = (
        "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tif (!IS_ERR_OR_NULL(filename))\n"
        "\t\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n"
        "#endif\n"
    )
    text = insert_before_first(text, "static int __do_execve_file(", decl, "exec decl")
    text = insert_after_once_in_scope(text, "static int __do_execve_file(", "int retval;\n", hook, "exec hook")
    return text


def patch_open(text: str) -> str:
    decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_faccessat(int *dfd, const char __user **filename_user, int *mode, int *flags);\n"
        "#endif\n\n"
    )
    hook = (
        "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n"
        "#endif\n"
    )
    text = insert_before_first(text, "SYSCALL_DEFINE3(faccessat,", decl, "faccessat decl")
    text = insert_after_once_in_scope(
        text, "SYSCALL_DEFINE3(faccessat,", "unsigned int lookup_flags = LOOKUP_FOLLOW;\n", hook, "faccessat hook"
    )
    return text


def patch_stat(text: str) -> str:
    statx_decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_stat(int *dfd, const char __user **filename_user, int *flags);\n"
        "#endif\n\n"
    )
    statx_hook = (
        "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_stat(&dfd, &filename, &flags);\n"
        "#endif\n"
    )
    newfstat_decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern void ksu_handle_newfstat_ret(unsigned int *fd, struct stat __user **statbuf_ptr);\n"
        "#endif\n\n"
    )
    newfstat_hook = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_newfstat_ret(&fd, &statbuf);\n"
        "#endif\n\n\t"
    )
    text = insert_before_first(text, "int vfs_statx(", statx_decl, "vfs_statx decl")
    text = insert_after_once_in_scope(
        text,
        "int vfs_statx(",
        "unsigned int lookup_flags = LOOKUP_FOLLOW | LOOKUP_AUTOMOUNT;\n",
        statx_hook,
        "vfs_statx hook",
    )
    text = insert_before_first(text, "SYSCALL_DEFINE2(newfstat,", newfstat_decl, "newfstat decl")
    text = insert_before_once_in_scope(
        text, "SYSCALL_DEFINE2(newfstat,", "return error;", newfstat_hook, "newfstat hook"
    )
    return text


def patch_read_write(text: str) -> str:
    decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern void ksu_handle_sys_read(unsigned int fd);\n"
        "#endif\n\n"
    )
    hook = (
        "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_sys_read(fd);\n"
        "#endif\n"
    )
    text = insert_before_first(text, "SYSCALL_DEFINE3(read,", decl, "sys_read decl")
    text = insert_after_once_in_scope(
        text, "SYSCALL_DEFINE3(read,", "ssize_t ret = -EBADF;\n", hook, "sys_read hook"
    )
    return text


def patch_input(text: str) -> str:
    decl = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "extern int ksu_handle_input_handle_event(unsigned int *type, unsigned int *code, int *value);\n"
        "#endif\n\n"
    )
    hook = (
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
        "\tksu_handle_input_handle_event(&type, &code, &value);\n"
        "#endif\n\n\t"
    )
    text = insert_before_first(text, "static void input_handle_event(", decl, "input_handle_event decl")
    text = insert_before_once_in_scope(
        text,
        "static void input_handle_event(",
        "int disposition = input_get_disposition(dev, type, code, &value);",
        hook,
        "input_handle_event hook",
    )
    return text


def patch_namespace(text: str) -> str:
    if re.search(r"int\s+path_umount\s*\(", text):
        return text
    backport = (
        "\nstatic int can_umount(const struct path *path, int flags)\n"
        "{\n"
        "\tstruct mount *mnt = real_mount(path->mnt);\n"
        "\n"
        "\tif (!may_mount())\n"
        "\t\treturn -EPERM;\n"
        "\tif (path->dentry != path->mnt->mnt_root)\n"
        "\t\treturn -EINVAL;\n"
        "\tif (!check_mnt(mnt))\n"
        "\t\treturn -EINVAL;\n"
        "\tif (mnt->mnt.mnt_flags & MNT_LOCKED)\n"
        "\t\treturn -EINVAL;\n"
        "\tif (flags & MNT_FORCE && !capable(CAP_SYS_ADMIN))\n"
        "\t\treturn -EPERM;\n"
        "\treturn 0;\n"
        "}\n"
        "\n"
        "int path_umount(struct path *path, int flags)\n"
        "{\n"
        "\tstruct mount *mnt = real_mount(path->mnt);\n"
        "\tint ret;\n"
        "\n"
        "\tret = can_umount(path, flags);\n"
        "\tif (!ret)\n"
        "\t\tret = do_umount(mnt, flags);\n"
        "\n"
        "\t/* we mustn't call path_put() as that would clear mnt_expiry_mark */\n"
        "\tdput(path->dentry);\n"
        "\tmntput_no_expire(mnt);\n"
        "\treturn ret;\n"
        "}\n"
    )
    # Place after may_mount() so may_mount(), check_mnt(), and do_umount() are all defined above it.
    anchor = "return ns_capable(current->nsproxy->mnt_ns->user_ns, CAP_SYS_ADMIN);\n}\n"
    return insert_after_once_in_scope(text, "static inline bool may_mount(void)", anchor, backport, "path_umount")


def patch_internal_h(text: str) -> str:
    if "path_umount(" in text:
        return text
    decl = "extern int path_umount(struct path *path, int flags);\n"
    return insert_after_once_in_scope(
        text, "struct mount;", "extern void __init mnt_init(void);\n", decl, "internal.h path_umount"
    )


def main():
    if len(sys.argv) != 2:
        print("Usage: python apply_ksu_hooks.py <kernel_src_root>", file=sys.stderr)
        sys.exit(1)

    root = os.path.abspath(sys.argv[1])
    targets = [
        ("kernel/reboot.c", patch_reboot),
        ("fs/exec.c", patch_exec),
        ("fs/open.c", patch_open),
        ("fs/stat.c", patch_stat),
        ("fs/read_write.c", patch_read_write),
        ("drivers/input/input.c", patch_input),
        ("fs/namespace.c", patch_namespace),
        ("fs/internal.h", patch_internal_h),
    ]
    for rel, fn in targets:
        p = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Missing target kernel file: {p}")
        patch_file(p, fn)
    print("All KernelSU-Next manual hooks verified/applied successfully.")


if __name__ == "__main__":
    main()
