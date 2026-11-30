"""Inspect and unpack verified Soda archives on Linux."""

import os
from pathlib import PurePosixPath
import shutil
import tarfile


def archive_path(root, name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Unsafe runner archive path: {name}")
    return root.joinpath(*relative.parts)


def payload_size(path):
    with tarfile.open(path, "r|*") as archive:
        return sum(member.size for member in archive if member.isfile())


def extract(path, root):
    """Extract files before links so an archive cannot redirect a write."""
    hard_links = []
    symbolic_links = []
    root = root.resolve()
    with tarfile.open(path, "r|*") as archive:
        for member in archive:
            destination = archive_path(root, member.name)
            if member.isdir():
                destination.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, destination.open("xb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                destination.chmod(0o600 | member.mode & 0o155)
            elif member.islnk():
                hard_links.append((destination, archive_path(root, member.linkname)))
            elif member.issym():
                symbolic_links.append((destination, member.linkname))
            else:
                raise ValueError(f"Unsupported runner archive entry: {member.name}")

    for destination, source in hard_links:
        if not source.is_file():
            raise ValueError(f"Invalid hard link in runner archive: {destination.name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, destination)

    for destination, target in symbolic_links:
        if (PurePosixPath(target).is_absolute()
                or destination.parent.resolve() != destination.parent
                or not (destination.parent / target).resolve().is_relative_to(root)):
            raise ValueError(f"Unsafe symbolic link in runner archive: {destination.name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.symlink_to(target)

    for destination, _target in symbolic_links:
        if not destination.resolve().is_relative_to(root):
            raise ValueError(f"Link leaves the runner archive: {destination.name}")
