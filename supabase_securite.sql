-- Paladium Outils : comptes et rôles (version 1.7.0 et plus)
-- À coller dans Supabase > SQL Editor > Run. On peut le relancer sans risque.
--
-- Après ça :
--   * sans e-mail + mot de passe valides, plus personne ne lit ni n'écrit les données
--     (l'URL et la clé « publishable » ne suffisent plus) ;
--   * seuls les comptes listés dans la table paladium_roles ont accès ;
--   * chacun ne peut écrire que SES données (celles de son pseudo) ;
--   * dans la trésorerie, seuls les rôles « chef » et « admin » peuvent modifier :
--     les modifications faites par un « membre » sont ignorées par tout le monde.

-- 1) Qui est qui : un compte (e-mail) = un pseudo (exactement celui mis dans l'app) + un rôle
create table if not exists public.paladium_roles (
  email  text primary key,
  pseudo text not null,
  role   text not null default 'membre' check (role in ('chef', 'admin', 'membre'))
);
alter table public.paladium_roles enable row level security;
revoke all on public.paladium_roles from anon, authenticated;

-- pseudo du compte connecté (null si le compte n'est pas dans la liste)
create or replace function public.paladium_mon_pseudo() returns text
  language sql stable security definer set search_path = public as $$
  select r.pseudo from public.paladium_roles r
  where lower(r.email) = lower(auth.jwt() ->> 'email') limit 1 $$;
revoke all on function public.paladium_mon_pseudo() from public, anon;
grant execute on function public.paladium_mon_pseudo() to authenticated;

-- liste visible par l'app : pseudo + rôle seulement (pas les e-mails)
create or replace view public.paladium_equipe as select pseudo, role from public.paladium_roles;
revoke all on public.paladium_equipe from anon;
grant select on public.paladium_equipe to authenticated;

-- 2) Données : lecture pour les comptes listés, écriture seulement sous son propre pseudo
alter table public.paladium_sync enable row level security;
drop policy if exists "acces equipe" on public.paladium_sync;
drop policy if exists "membres connectes" on public.paladium_sync;
drop policy if exists "lecture membres" on public.paladium_sync;
drop policy if exists "ajout ses donnees" on public.paladium_sync;
drop policy if exists "modif ses donnees" on public.paladium_sync;
drop policy if exists "suppr ses donnees" on public.paladium_sync;
revoke all on public.paladium_sync from anon;
create policy "lecture membres" on public.paladium_sync for select to authenticated
  using (public.paladium_mon_pseudo() is not null);
create policy "ajout ses donnees" on public.paladium_sync for insert to authenticated
  with check (lower(player) = lower(public.paladium_mon_pseudo()));
create policy "modif ses donnees" on public.paladium_sync for update to authenticated
  using (lower(player) = lower(public.paladium_mon_pseudo()))
  with check (lower(player) = lower(public.paladium_mon_pseudo()));
create policy "suppr ses donnees" on public.paladium_sync for delete to authenticated
  using (lower(player) = lower(public.paladium_mon_pseudo()));
grant select, insert, update, delete on public.paladium_sync to authenticated;

-- 3) Ajouter les joueurs (à adapter, puis Run). Pour changer un rôle, relancer avec le nouveau rôle.
-- insert into public.paladium_roles (email, pseudo, role) values
--   ('chef@exemple.fr',   'Wallkdono', 'chef'),
--   ('joueur@exemple.fr', 'TirixL2L',  'membre')
-- on conflict (email) do update set pseudo = excluded.pseudo, role = excluded.role;
