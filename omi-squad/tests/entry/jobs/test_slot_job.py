"""slot_job.py on real git repos: the same script runs inside the containers."""
import subprocess
import unittest

from helpers import JobRepos, commit, git, job


class SlotJob(JobRepos):
    def test_prepare_creates_then_resumes(self):
        path, data = self.clone("OMI-1")
        self.assertTrue(data["created"])
        self.assertEqual(data["base_sha"], self.develop0)
        commit(path, {"a.txt": "changed\n"}, "feat: one")
        _, fin = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: x")
        other = self.tmp / "other-slot"
        code, again = job("slot_job", "prepare", "--repo", other, "--hub", self.hub, "--branch", "task/OMI-1")
        self.assertEqual(code, 0, again)
        self.assertFalse(again["created"])
        self.assertEqual(again["head_sha"], fin["head_sha"])
        self.assertEqual(git(other, "branch", "--show-current"), "task/OMI-1")

    def _prepare(self, path, *extra):
        return job("slot_job", "prepare", "--repo", path, "--hub", self.hub, "--branch", "task/OMI-1", *extra)

    def test_prepare_keep_work_pushes_a_commit_the_hub_has_no_branch_for(self):
        # Catches: a rerun's prepare dropping commits never pushed (an infra/quota stop) because the hub
        # had no task branch yet to stay on.
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "mine\n"}, "feat: one")
        head = git(path, "rev-parse", "HEAD")
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual((data["rescued"], data["created"]), (True, False))
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), head)
        self.assertEqual(data["head_sha"], head)

    def test_prepare_keep_work_pushes_uncommitted_changes(self):
        # Catches: uncommitted work dropped by prepare's checkout, never committed first.
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["rescued"])
        self.assertEqual(git(self.hub, "show", "task/OMI-1:new.txt"), "x")
        self.assertEqual(data["head_sha"], git(self.hub, "rev-parse", "task/OMI-1"))

    def test_prepare_without_keep_work_drops_unpushed_work(self):
        # Catches: the gate/reviewer/merge slots suddenly pushing their own local changes.
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "mine\n"}, "feat: one")
        code, data = self._prepare(path)
        self.assertEqual(code, 0, data)
        self.assertFalse(data["rescued"])
        self.assertEqual(git(self.hub, "branch", "--list", "task/OMI-1"), "")

    def test_prepare_keep_work_with_nothing_new_takes_the_rebased_hubs_head(self):
        # Catches: an empty slot forcing its old branch over the hub's rebased one.
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        rebased = self._rebase_on_hub()
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual((data["rescued"], data["created"]), (False, False))
        self.assertEqual(data["head_sha"], rebased)
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), rebased)

    def test_prepare_keep_work_fails_when_the_hub_branch_moved(self):
        # Catches: prepare overwriting the hub's moved branch, or dropping the slot's commits silently.
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        commit(path, {"a.txt": "two\n"}, "feat: two")
        head = git(path, "rev-parse", "HEAD")
        rebased = self._rebase_on_hub()
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 1, data)
        self.assertIn("error", data)
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), rebased)
        self.assertEqual(git(path, "rev-parse", "HEAD"), head)

    def test_prepare_keep_work_on_a_missing_clone_clones_as_today(self):
        # Catches: rescue running before the clone exists, so a fresh slot cannot be prepared.
        path = self.tmp / "fresh-slot"
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual((data["rescued"], data["created"]), (False, True))
        self.assertEqual(git(path, "branch", "--show-current"), "task/OMI-1")

    def test_prepare_removes_the_index_lock_of_a_killed_git(self):
        # Catches: a gate container stopped in the middle of a git command failing every later gate.
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        (path / ".git" / "index.lock").write_text("", encoding="utf-8")
        code, data = job("slot_job", "prepare", "--repo", path, "--hub", self.hub, "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)

    def test_prepare_picks_up_a_new_hub_tag_and_keeps_a_local_only_tag(self):
        # Catches: prepare fetching without --tags, so a tag made in the hub after the
        # clone (pointing at a commit no fetched branch reaches, which git's default
        # tag-following does not pick up) never reaches the slot; and --prune dropping
        # a local-only tag.
        path, _ = self.clone("OMI-1")
        git(path, "tag", "local-only")
        home, _ = self.clone("tagger")
        git(home, "checkout", "-q", "--orphan", "orphanbr")
        (home / "orphan.txt").write_text("orphan\n", encoding="utf-8")
        git(home, "add", "-A"); git(home, "commit", "-q", "-m", "orphan")
        git(home, "tag", "v9")
        git(home, "push", "-q", "origin", "refs/tags/v9")
        code, data = job("slot_job", "prepare", "--repo", path, "--hub", self.hub, "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(git(path, "rev-parse", "v9"), git(self.hub, "rev-parse", "v9"))
        self.assertEqual(git(path, "tag", "-l", "local-only"), "local-only")

    def test_prepare_updates_a_moved_hub_tag(self):
        # Catches: a tag moved in the hub staying at its old sha in the clone (the fetch
        # needs --force as well as --tags).
        path, _ = self.clone("OMI-1")
        git(path, "tag", "v9")
        home, _ = self.clone("mover")
        git(home, "tag", "v9", "HEAD")
        git(home, "push", "-q", "origin", "refs/tags/v9")
        commit(home, {"moved.txt": "moved\n"}, "feat: moved")
        git(home, "tag", "-f", "v9")
        git(home, "push", "-q", "--force", "origin", "refs/tags/v9")
        self.assertNotEqual(git(path, "rev-parse", "v9"), git(home, "rev-parse", "v9"))
        code, data = job("slot_job", "prepare", "--repo", path, "--hub", self.hub, "--branch", "task/OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual(git(path, "rev-parse", "v9"), git(home, "rev-parse", "v9"))

    def test_finish_commits_leftovers(self):
        path, _ = self.clone("OMI-1")
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        code, data = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: left")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["committed_leftovers"])
        self.assertEqual(data["files"], ["new.txt"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), data["head_sha"])

    def test_finish_nothing_left(self):
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "y\n"}, "feat: y")
        _, data = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: left")
        self.assertFalse(data["committed_leftovers"])
        self.assertEqual(data["files"], ["a.txt"])

    def _finish(self, path):
        code, data = job("slot_job", "finish", "--repo", path, "--branch", "task/OMI-1", "--message", "chore: left")
        self.assertEqual(code, 0, data)
        return data

    def test_finish_in_a_rebase_pushes_the_tip_from_before_it(self):
        # Catches: conflict markers committed as leftovers and the commits still to replay lost on the hub.
        for options in ((), ("--apply",)):   # the merge and the apply backend keep different state dirs
            with self.subTest(options=options):
                self.tearDown()
                self.setUp()
                self._finish_in_a_stopped_rebase(*options)

    def _finish_in_a_stopped_rebase(self, *options):
        path, head = self._stopped_mid_rebase(True, *options)
        data = self._finish(path)
        self.assertFalse(data["committed_leftovers"])
        self.assertEqual((data["head_sha"], git(self.hub, "rev-parse", "task/OMI-1")), (head, head))
        self.assertNotIn("<<<<<<<", git(self.hub, "show", "task/OMI-1:a.txt"))
        self.assertEqual(git(self.hub, "show", "task/OMI-1:c.txt"), "c")

    def test_finish_in_a_rebase_leaves_the_conflict_for_the_resumed_session(self):
        # Catches: the push staging the conflicted file, so a resumed `git rebase --continue` keeps the markers.
        path, _ = self._stopped_mid_rebase(conflict=True)
        self._finish(path)
        self.assertEqual(git(path, "diff", "--name-only", "--diff-filter=U"), "a.txt")
        (path / "a.txt").write_text("resolved\n", encoding="utf-8")
        git(path, "add", "a.txt")
        subprocess.run(["git", "-C", str(path), "-c", "core.editor=true", "rebase", "--continue"], check=True,
                       capture_output=True)
        self.assertEqual(git(path, "log", "--format=%s", "origin/develop..HEAD"), "feat: two\nfeat: one")

    def test_finish_in_a_stopped_am_still_pushes_the_leftovers(self):
        # Catches: `rebase-apply` alone read as a rebase, so a stopped `git am` pushes no leftovers.
        path, _ = self.clone("OMI-1")
        dev = self.tmp / "dev"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(self.hub), str(dev)], check=True)
        git(dev, "config", "user.name", "dev")
        git(dev, "config", "user.email", "dev@localhost")
        commit(dev, {"b.txt": "theirs\n"}, "feat: patch")
        patch = self.tmp / "p.patch"
        patch.write_text(git(dev, "format-patch", "--stdout", "-1") + "\n", encoding="utf-8")
        commit(path, {"b.txt": "mine\n"}, "feat: one")
        stopped = subprocess.run(["git", "-C", str(path), "am", str(patch)], capture_output=True)
        self.assertNotEqual(stopped.returncode, 0)
        self.assertTrue((path / ".git" / "rebase-apply" / "applying").exists())
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        data = self._finish(path)
        self.assertTrue(data["committed_leftovers"])
        self.assertEqual(git(self.hub, "show", "task/OMI-1:new.txt"), "x")

    def test_reset_cleans_slot(self):
        path, _ = self.clone("OMI-1")
        (path / "junk.txt").write_text("x", encoding="utf-8")
        code, _ = job("slot_job", "reset", "--repo", path, "--delete", "task/OMI-1")
        self.assertEqual(code, 0)
        self.assertEqual(git(path, "branch", "--show-current"), "develop")
        self.assertEqual(git(path, "status", "--porcelain"), "")
        self.assertNotIn("task/OMI-1", git(path, "branch"))

    def rescue(self, path, branch="task/OMI-1"):
        code, data = job("slot_job", "rescue", "--repo", path, "--branch", branch, "--base", "develop",
                         "--message", "chore: left")
        self.assertEqual(code, 0, data)
        return data

    def test_rescue_pushes_a_commit_the_hub_has_no_branch_for(self):
        # Catches: the first run's commits left in the container because no origin/<branch> exists to compare with.
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "mine\n"}, "feat: one")
        data = self.rescue(path)
        self.assertEqual((data["pushed"], data["committed_leftovers"], data["files"]), (True, False, ["a.txt"]))
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), git(path, "rev-parse", "HEAD"))
        self.assertEqual(data["head_sha"], git(path, "rev-parse", "HEAD"))

    def test_rescue_pushes_a_commit_newer_than_the_hub_branch(self):
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        commit(path, {"a.txt": "two\n"}, "feat: two")
        self.assertTrue(self.rescue(path)["pushed"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), git(path, "rev-parse", "HEAD"))

    def test_rescue_commits_and_pushes_uncommitted_work(self):
        # Catches: only commits compared, so an untracked or changed file is dropped by the next prepare.
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        data = self.rescue(path)
        self.assertEqual((data["pushed"], data["committed_leftovers"]), (True, True))
        self.assertEqual(git(self.hub, "show", "task/OMI-1:new.txt"), "x")

    def test_rescue_removes_the_index_lock_of_a_killed_git(self):
        # Catches: an agent stopped in the middle of `git add` blocking every later rescue.
        path, _ = self.clone("OMI-1")
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        (path / ".git" / "index.lock").write_text("", encoding="utf-8")
        self.assertTrue(self.rescue(path)["pushed"])

    def _stopped_mid_rebase(self, conflict, *options):
        """A slot whose agent was killed inside `git rebase origin/develop`, its two commits never pushed. Returns
        (slot path, the task branch's sha)."""
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "mine\n"}, "feat: one")
        commit(path, {"c.txt": "c\n"}, "feat: two")
        head = git(path, "rev-parse", "HEAD")
        dev = self.tmp / "dev"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(self.hub), str(dev)], check=True)
        git(dev, "config", "user.name", "dev")
        git(dev, "config", "user.email", "dev@localhost")
        commit(dev, {"a.txt" if conflict else "b.txt": "theirs\n"}, "feat: elsewhere")
        git(dev, "push", "-q")
        git(path, "fetch", "-q", "origin")
        # without a conflict: `--exec false` pauses the rebase after the first commit
        stopped = subprocess.run(["git", "-C", str(path), "rebase", *([] if conflict else ["--exec", "false"]), *options,
                                  "origin/develop"], capture_output=True)
        self.assertNotEqual(stopped.returncode, 0)
        self.assertEqual(git(path, "branch", "--show-current"), "")
        return path, head

    def test_rescue_of_a_slot_stopped_mid_rebase_pushes_the_task_branch(self):
        # Catches: the detached HEAD of a rebase read as another branch, so the task branch's commits are dropped.
        path, head = self._stopped_mid_rebase(conflict=False)
        (path / ".git" / "index.lock").write_text("", encoding="utf-8")   # removed before the abort needs the index
        self.assertTrue(self.rescue(path)["pushed"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), head)
        self.assertEqual(git(path, "branch", "--show-current"), "task/OMI-1")

    def test_rescue_of_a_slot_stopped_on_a_rebase_conflict_pushes_the_task_branch(self):
        # Catches: conflict markers committed as leftovers, or the index left unmerged so `prepare` always fails.
        path, head = self._stopped_mid_rebase(conflict=True)
        data = self.rescue(path)
        self.assertEqual((data["pushed"], data["committed_leftovers"]), (True, False))
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), head)
        code, data = job("slot_job", "prepare", "--repo", path, "--hub", self.hub, "--branch", "task/OMI-1")
        self.assertEqual((code, data.get("head_sha")), (0, head), data)

    def test_rescue_of_a_rebase_git_cannot_abort_is_an_error_naming_the_file(self):
        # Catches: a refused abort read as "another branch": `pushed: false`, then the next prepare drops the commits.
        path, head = self._stopped_mid_rebase(conflict=False)
        (path / "c.txt").write_text("untracked\n", encoding="utf-8")   # a commit not yet replayed adds this file
        code, data = job("slot_job", "rescue", "--repo", path, "--branch", "task/OMI-1")
        self.assertEqual(code, 1, data)
        self.assertTrue(data["error"].startswith("HEAD is detached: "), data)
        self.assertIn("c.txt", data["error"])
        self.assertEqual(git(path, "rev-parse", "task/OMI-1"), head)
        self.assertEqual((path / "c.txt").read_text(encoding="utf-8"), "untracked\n")
        (path / "c.txt").unlink()   # what blocked it is gone: the next rescue pushes
        self.assertTrue(self.rescue(path)["pushed"])
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), head)

    def _detached_after_finish(self):
        """A finished slot, its HEAD then detached at the pushed commit: (path, the pushed sha)."""
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        head = git(path, "rev-parse", "HEAD")
        git(path, "checkout", "-q", "--detach", "HEAD")
        self.assertEqual(git(path, "branch", "--show-current"), "")
        return path, head

    def test_prepare_keep_work_on_a_detached_head_after_finish(self):
        # Catches: a slot finish detached (a timed-out run's push leaves it so) failing the next prepare's
        # rescue, so the rerun never starts though nothing is unpushed (fix-1).
        path, head = self._detached_after_finish()
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual((data["rescued"], data["created"]), (False, False))
        self.assertEqual(data["head_sha"], head)

    def test_prepare_keep_work_on_a_detached_head_after_finish_and_branch_deleted(self):
        # Catches: a finished slot whose local task branch was deleted while HEAD stays detached at the
        # pushed commit, so rescue's `known..ref` compare has no ref and prepare fails (fix-2).
        path, head = self._detached_after_finish()
        git(path, "branch", "-D", "task/OMI-1")
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 0, data)
        self.assertEqual((data["rescued"], data["created"]), (False, False))
        self.assertEqual(data["head_sha"], head)

    def test_rescue_of_a_detached_head_with_nothing_unpushed_pushes_nothing(self):
        # Catches: a clean detached HEAD known to the hub read as work to protect, erroring every later rescue.
        path, _ = self._detached_after_finish()
        self.assertEqual(self.rescue(path), {"pushed": False})

    def test_prepare_keep_work_fails_on_a_detached_head_with_an_unpushed_commit(self):
        # Catches: a detached HEAD holding a commit the hub does not know dropped by prepare's checkout.
        path, _ = self._detached_after_finish()
        commit(path, {"a.txt": "two\n"}, "feat: two")
        head = git(path, "rev-parse", "HEAD")
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 1, data)
        self.assertTrue(data["error"].startswith("HEAD is detached: "), data)
        self.assertEqual(git(path, "rev-parse", "HEAD"), head)

    def test_prepare_keep_work_fails_on_a_detached_head_with_only_the_task_branch_ahead(self):
        # Catches: HEAD known to the hub but the local task branch ahead, read as nothing to push and dropped.
        path, _ = self._detached_after_finish()
        git(path, "checkout", "-q", "task/OMI-1")
        commit(path, {"a.txt": "two\n"}, "feat: on the task branch")
        task_head = git(path, "rev-parse", "task/OMI-1")
        git(path, "checkout", "-q", "--detach", "origin/task/OMI-1")
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 1, data)
        self.assertTrue(data["error"].startswith("HEAD is detached: "), data)
        self.assertEqual(git(path, "rev-parse", "task/OMI-1"), task_head)

    def test_prepare_keep_work_on_a_detached_head_with_a_dirty_tree_fails(self):
        # Catches: uncommitted work on a detached HEAD committed nowhere, dropped by prepare's checkout.
        path, _ = self._detached_after_finish()
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        code, data = self._prepare(path, "--keep-work", "--message", "chore: leftovers of OMI-1")
        self.assertEqual(code, 1, data)
        self.assertTrue(data["error"].startswith("HEAD is detached: "), data)
        self.assertEqual((path / "new.txt").read_text(encoding="utf-8"), "x\n")

    def test_rescue_with_the_base_branch_checked_out_pushes_nothing(self):
        # Catches: a slot reset to the base branch, before `prepare` ran, stopping as an error.
        path, _ = self.clone("OMI-1")
        git(path, "checkout", "-q", "-B", "develop", "origin/develop")
        self.assertEqual(self.rescue(path), {"pushed": False})

    def test_rescue_with_the_base_branch_checked_out_pushes_the_task_branch(self):
        # Catches: an agent stopped while on `develop`: its task commits read as "nothing to push", then dropped.
        for key, pushed_before in (("OMI-1", False), ("OMI-2", True)):   # without and with a tracking ref
            with self.subTest(pushed_before=pushed_before):
                path = self.task_commit(key, {"a.txt": "one\n"}) if pushed_before else self.clone(key)[0]
                commit(path, {"a.txt": "mine\n"}, "feat: mine")
                head = git(path, "rev-parse", "HEAD")
                git(path, "checkout", "-q", "-B", "develop", "origin/develop")
                commit(path, {"other.txt": "x\n"}, "feat: on develop")
                data = self.rescue(path, f"task/{key}")
                self.assertEqual(data, {"pushed": True, "head_sha": head, "committed_leftovers": False,
                                        "files": ["a.txt"]})
                self.assertEqual(git(self.hub, "rev-parse", f"task/{key}"), head)
                self.assertEqual(git(self.hub, "rev-parse", "develop"), self.develop0)
                self.assertEqual(self.rescue(path, f"task/{key}"), {"pushed": False})   # nothing left

    def test_rescue_with_uncommitted_changes_on_another_branch_is_an_error_naming_it(self):
        # Catches: work of unknown origin dropped by the next prepare, or committed to the task branch.
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "mine\n"}, "feat: one")
        git(path, "checkout", "-q", "-B", "develop", "origin/develop")
        (path / "new.txt").write_text("x\n", encoding="utf-8")
        code, data = job("slot_job", "rescue", "--repo", path, "--branch", "task/OMI-1")
        self.assertEqual(code, 1, data)
        self.assertIn("uncommitted changes on develop", data["error"])
        self.assertEqual((path / "new.txt").read_text(encoding="utf-8"), "x\n")
        self.assertEqual(git(self.hub, "branch", "--list", "task/*"), "")

    def test_rescue_of_a_clean_pushed_branch_pushes_nothing(self):
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        self.assertEqual(self.rescue(path), {"pushed": False})

    def test_rescue_of_an_untouched_new_branch_pushes_nothing(self):
        path, _ = self.clone("OMI-1")
        self.assertEqual(self.rescue(path), {"pushed": False})
        self.assertEqual(git(self.hub, "branch", "--list", "task/OMI-1"), "")

    def _rebase_on_hub(self):
        """Another clone rewrites the hub's task branch, as the merge's rebase does. Returns its new sha."""
        other = self.tmp / "rebaser"
        job("slot_job", "prepare", "--repo", other, "--hub", self.hub, "--branch", "task/OMI-1")
        git(other, "-c", "user.name=m", "-c", "user.email=m@localhost", "commit", "-q", "--amend", "-m", "feat: rebased")
        git(other, "push", "-q", "--force", "origin", "HEAD:refs/heads/task/OMI-1")
        return git(self.hub, "rev-parse", "task/OMI-1")

    def test_rescue_leaves_a_branch_rebased_after_the_last_push(self):
        # Catches: a fetch before the comparison making the old commits look unpushed, then pushed over the rebase.
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        rebased = self._rebase_on_hub()
        self.assertEqual(self.rescue(path), {"pushed": False})
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), rebased)

    def test_rescue_never_overwrites_a_hub_branch_that_moved(self):
        # Catches: new local work forced over a rebased hub branch.
        path = self.task_commit("OMI-1", {"a.txt": "one\n"})
        commit(path, {"a.txt": "two\n"}, "feat: two")
        rebased = self._rebase_on_hub()
        code, data = job("slot_job", "rescue", "--repo", path, "--branch", "task/OMI-1")
        self.assertEqual(code, 1, data)
        self.assertEqual(git(self.hub, "rev-parse", "task/OMI-1"), rebased)

    def test_rescue_without_the_branch_checked_out_pushes_nothing(self):
        path, _ = self.clone("OMI-1")
        commit(path, {"a.txt": "mine\n"}, "feat: one")
        self.assertEqual(self.rescue(path, "task/OMI-2"), {"pushed": False})
        self.assertEqual(git(self.hub, "branch", "--list", "task/*"), "")

    def test_rescue_of_a_missing_clone_pushes_nothing(self):
        self.assertEqual(self.rescue(self.tmp / "nowhere"), {"pushed": False})


if __name__ == "__main__":
    unittest.main()
