-- Paladium Outils : table de synchro d'équipe (à coller dans Supabase > SQL Editor > Run)
-- Puis lancer supabase_securite.sql pour réserver l'accès aux membres qui ont un compte.
create table public.paladium_sync (
  team text not null,
  kind text not null,
  scope text not null default '',
  player text not null,
  data jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (team, kind, scope, player)
);
alter table public.paladium_sync enable row level security;
create policy "acces equipe" on public.paladium_sync
  for all to anon using (true) with check (true);
grant select, insert, update, delete on public.paladium_sync to anon;
create or replace function public.paladium_touch() returns trigger
  language plpgsql as $$ begin new.updated_at = now(); return new; end $$;
create trigger paladium_touch before insert or update on public.paladium_sync
  for each row execute function public.paladium_touch();
