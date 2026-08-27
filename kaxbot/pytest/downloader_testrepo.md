# Downloader's test repo reference

This file can be used as a reference on what repo contains
if some dev will want to add more test in future.

Branch master
---

**Commit:** 83465f5d1ef4e6499940b700f094051cea630810
**Commit message:** Initial commit, prepare files.
**Tree status:**
```
downloader_testrepo/
    ├── mycog
A   │   ├── __init__.py
A   ├── sample_file1.txt
A   └── sample_file2.txt
```
---
**Commit:** 8e601596239a23f6417c49fb45068d2b2c89272b
**Tag:** lightweight
**Commit message:** Add, modify, rename and remove a file.
**Tree status:**
```
downloader_testrepo/
    ├── mycog/
M   │   ├── __init__.py
A   ├── added_file.txt
D   ├── sample_file1.txt
R   └── sample_file2.txt -> sample_file3.txt
```
---
**Commit:** 54d8df9e86af33c0dcd96bc84919ad992f995ed1
**Tag:** annotated (sha1: 3494f4504eb30d0f35e79f655d2adab53eecf937)
**Commit message:** Remove mycog.
**Tree status:**
```
downloader_testrepo/
D   ├── mycog/
D   │   ├── __init__.py
    ├── added_file.txt
    └── sample_file3.txt
```
---
**Commit:** 597b6caa0f9641436c40cf5261095fab1716188b
**Commit message:** One commit after mycog removal.
**Tree status:**
```
downloader_testrepo/
    ├── added_file.txt
    ├── sample_file3.txt
A   └── sample_file4.txt
```

Branch with persistent HEAD
---

**Commit:** 86259ac88dc496b63d5347102e133a876a9dedd4
**Branch:** dont_add_commits
**Commit message:** Don't edit this, this is used for tests for current commit, latest commit, full sha1 from branch name.
**Tree status:**
```
downloader_testrepo/
A   └── sample_file1.txt
```

Branches with ambiguous commits (179c8af6)
---

**Commit:** 179c8af64e332e33741ff2f122672bb7f7414746
**Branch:** ambiguous_1
**Commit message:** Ambiguous commit 23967
**Tree status:**
```
downloader_testrepo/
A   └── sample_file1.txt
```


**Commit:** 179c8af60124183f34d6d2c37aad9f33864d04ff
**Branch:** ambiguous_2
**Commit message:** Ambiguous commit 75234
**Tree status:**
```
downloader_testrepo/
A   └── sample_file1.txt
```


Branch with ambiguous tag (7575)
---

**Commit:** 75751ad58f49c7ae71d75908fb6fbe9314d4511e
**Branch:** ambiguous_with_tag
**Tag:** ambiguous_tag_66387 (sha1: 75751ad5fc984898f140c070722ee3e6643af70a)
**Commit message:** Commit ambiguous with tag.
**Tree status:**

```
downloader_testrepo/
A   └── sample_file1.txt
```
