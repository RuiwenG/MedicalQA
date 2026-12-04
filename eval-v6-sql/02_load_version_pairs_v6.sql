-- Matches the five groups in versions.json shipped with both v6 site folders.
-- Loads batch 1 (versions 1-5, 5 x 5 Q&As, Qwen3.5-Plus pilot) of the v6 study into public.version_pairs_v6.
-- qa_data.json sha256: c5252c45b784cb46a0bd56f82acf56bfea5aa2cfc7d2442c0a850afdc6992ae3
--
-- Run after 01_create_v6.sql and before sharing the site. Existing selections,
-- assignments, and ratings cause this transaction to stop before any write.

begin;
select pg_advisory_xact_lock(hashtext('public.claim_version_v6'));

do $$
begin
    if (select count(*) from public.study_settings_v6) <> 1 then
        raise exception 'expected one v6 study-settings row; nothing changed';
    end if;
    if exists (select 1 from public.version_pairs_v6)
       or exists (select 1 from public.assignments_v6)
       or exists (select 1 from public.ratings_v6) then
        raise exception
            'version_pairs_v6 is already loaded or assignments exist; nothing changed';
    end if;
end
$$;

-- Configure this unused study only. Existing assignments/pairs are guarded above.
update public.study_settings_v6 set pairs_per_version = 5;

insert into public.version_pairs_v6
    (eval_version, position, qa_uid, dataset, video, approach)
values
    (1, 1, 'FTD_v1_SingleAgent-qwen3.5-plus-bad-v3_q9', 'FTD', 1, 'SingleAgent-qwen3.5-plus-bad-v3'),
    (1, 2, 'ODJ_v13_SingleAgent-qwen3.5-plus-v3_q1', 'ODJ', 13, 'SingleAgent-qwen3.5-plus-v3'),
    (1, 3, 'ODJ_v11_SingleAgent-qwen3.5-plus-v3_q2', 'ODJ', 11, 'SingleAgent-qwen3.5-plus-v3'),
    (1, 4, 'ODJ_v1_SingleAgent-qwen3.5-plus-v3_q6', 'ODJ', 1, 'SingleAgent-qwen3.5-plus-v3'),
    (1, 5, 'ODJ_v19_SingleAgent-qwen3.5-plus-v3_q4', 'ODJ', 19, 'SingleAgent-qwen3.5-plus-v3'),
    (2, 1, 'FTD_v4_SingleAgent-qwen3.5-plus-v3_q9', 'FTD', 4, 'SingleAgent-qwen3.5-plus-v3'),
    (2, 2, 'ODJ_v25_SingleAgent-qwen3.5-plus-v3_q11', 'ODJ', 25, 'SingleAgent-qwen3.5-plus-v3'),
    (2, 3, 'ODJ_v10_SingleAgent-qwen3.5-plus-v3_q7', 'ODJ', 10, 'SingleAgent-qwen3.5-plus-v3'),
    (2, 4, 'SUP_v25_SingleAgent-qwen3.5-plus-v3_q37', 'SUP', 25, 'SingleAgent-qwen3.5-plus-v3'),
    (2, 5, 'SUP_v22_SingleAgent-qwen3.5-plus-bad-v3_q11', 'SUP', 22, 'SingleAgent-qwen3.5-plus-bad-v3'),
    (3, 1, 'SUP_v5_SingleAgent-qwen3.5-plus-v3_q7', 'SUP', 5, 'SingleAgent-qwen3.5-plus-v3'),
    (3, 2, 'SUP_v13_SingleAgent-qwen3.5-plus-v3_q2', 'SUP', 13, 'SingleAgent-qwen3.5-plus-v3'),
    (3, 3, 'SUP_v22_SingleAgent-qwen3.5-plus-bad-v3_q27', 'SUP', 22, 'SingleAgent-qwen3.5-plus-bad-v3'),
    (3, 4, 'ODJ_v29_SingleAgent-qwen3.5-plus-v3_q3', 'ODJ', 29, 'SingleAgent-qwen3.5-plus-v3'),
    (3, 5, 'SUP_v21_SingleAgent-qwen3.5-plus-v3_q28', 'SUP', 21, 'SingleAgent-qwen3.5-plus-v3'),
    (4, 1, 'ODJ_v29_SingleAgent-qwen3.5-plus-v3_q1', 'ODJ', 29, 'SingleAgent-qwen3.5-plus-v3'),
    (4, 2, 'SUP_v13_SingleAgent-qwen3.5-plus-bad-v3_q6', 'SUP', 13, 'SingleAgent-qwen3.5-plus-bad-v3'),
    (4, 3, 'ODJ_v21_SingleAgent-qwen3.5-plus-v3_q1', 'ODJ', 21, 'SingleAgent-qwen3.5-plus-v3'),
    (4, 4, 'SUP_v21_SingleAgent-qwen3.5-plus-v3_q17', 'SUP', 21, 'SingleAgent-qwen3.5-plus-v3'),
    (4, 5, 'FTD_v2_SingleAgent-qwen3.5-plus-v3_q5', 'FTD', 2, 'SingleAgent-qwen3.5-plus-v3'),
    (5, 1, 'ODJ_v28_SingleAgent-qwen3.5-plus-v3_q5', 'ODJ', 28, 'SingleAgent-qwen3.5-plus-v3'),
    (5, 2, 'ODJ_v11_SingleAgent-qwen3.5-plus-v3_q1', 'ODJ', 11, 'SingleAgent-qwen3.5-plus-v3'),
    (5, 3, 'ODJ_v21_SingleAgent-qwen3.5-plus-v3_q5', 'ODJ', 21, 'SingleAgent-qwen3.5-plus-v3'),
    (5, 4, 'SUP_v22_SingleAgent-qwen3.5-plus-bad-v3_q9', 'SUP', 22, 'SingleAgent-qwen3.5-plus-bad-v3'),
    (5, 5, 'SUP_v14_SingleAgent-qwen3.5-plus-v3_q8', 'SUP', 14, 'SingleAgent-qwen3.5-plus-v3');

do $$
begin
    if (select count(*) from public.version_pairs_v6) <> 25 then
        raise exception 'expected 25 version pairs';
    end if;
end
$$;

commit;
