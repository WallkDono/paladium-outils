-- Paladium Outils : réserver les données aux membres qui ont un compte (version 1.6.0 et plus)
-- À coller dans Supabase > SQL Editor > Run, une seule fois.
-- Après ça, sans e-mail + mot de passe valides, plus personne ne peut lire ni écrire les données,
-- même avec l'URL et la clé « publishable ».
drop policy if exists "acces equipe" on public.paladium_sync;
drop policy if exists "membres connectes" on public.paladium_sync;
revoke all on public.paladium_sync from anon;
alter table public.paladium_sync enable row level security;
create policy "membres connectes" on public.paladium_sync
  for all to authenticated using (true) with check (true);
grant select, insert, update, delete on public.paladium_sync to authenticated;
