# A laptop can sleep through a retry

A short wait for an agent to finish can last all night if the laptop
sleeps. By morning the owner may have pinned a version or installed the
update elsewhere. The decision made before the wait has aged too.

On the regression branch we moved a fake clock past the deadline and
checked whether a mock installer ran. We also changed the pin, switched
channels and simulated a separate install. All four cases reached the
installer on the earlier revision. Rechecking after the wait kept it
idle in all four. These tests say nothing about whether a sleeping
machine will wake up to run the job.
