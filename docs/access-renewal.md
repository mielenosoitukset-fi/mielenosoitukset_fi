# Admin access renewal

The existing January and July review rounds cover stamped accounts. The last response day is 31 December or 30 June in Helsinki. The holder can use a personal link or answer the overdue question at sign-in. A submitted answer closes the prompt. A pending reactivation does not block ordinary use.

## Rollout

1. Deploy compatible Hallinto and site versions together. Keep confirmations paused during version skew. Legacy orders lack a round and answer version and must be prepared again. Verify OT authority, a distinct OT verifier unless Hallinto confirms the sole-member exception, existing grant management and rank requirements, and the protected accounts before enforcing a deadline.
2. Check the existing scope with `python scripts/access_review.py stamp`. This is a dry run. The separate `stamp --apply` operation enrolls newly elevated accounts. The reminder worker does not enroll anyone.
3. Configure the signing key, HTTPS reply base and monitored reply address. Verify the email worker, scheduler and test inbox. Run `python scripts/access_review.py remind` to count due accounts without sending. `ACCESS_REVIEW_CONTACT_ENABLED` permits manual delivery, including the explicit `remind --send` command. The scheduled job also needs `ACCESS_REVIEW_REMINDERS_ENABLED`. The deployed site enables these and enforcement by default only with a protected operator ID, a non-default signing key and the approved reply origin. Explicit settings in config.yaml take priority. Other environments default to off.
4. The job `access_review_reminders` checks every six hours. It invites holders 45 days before the deadline and reminds them 30, 14, 7, 3 and 1 day before, on the deadline and weekly thereafter. A missed run catches up with only the latest message. The job skips protected and inactive accounts, accounts without current rights or email, and answered rounds. An unreachable marker is not an answer. Queue insertion is not proof of delivery.
5. `ACCESS_REVIEW_ENFORCE` controls the sign-in question and temporary restriction. No role is deleted. Confirm that an unanswered test account reaches `/ylla-vastaus` after authentication, can log out, and regains ordinary navigation after answering. A signed answer link lasts at most 120 days and stops working when the round changes.

Run `python scripts/access_review.py status` with the service configuration. The release log reports only booleans from the default production configuration. Confirm any service-specific override separately. Job registration does not prove execution or delivery. Check the last completed run and mail queue before repeating a send.

## Decisions and recovery

An on-time response stays in ordinary review. The site reports an overdue missing answer as `awaiting_reply` and an overdue response as `awaiting_ot`. Review the actual response before deciding. If the holder requests only a subset, process the reduction separately and obtain a fresh answer about the remaining rights.

The signed order carries one account, `review_deadline` and `review_reply_at` exactly as supplied by the list. Only late restoration carries `reactivation_group_id`, the OT group from the Hallinto authority register. A changed answer invalidates a prepared order. Reload the case before retrying and reconcile the existing receipt first. The next deadline advances only on a successful confirmation.

To stop scheduled mail, turn off the reminder switch and check existing queue entries. Keep the enforcement switch independent. Turning enforcement off lifts the temporary restriction for every affected account. Rolling back to the old site code restores the previous lapse rule, including for timely respondents awaiting review.
