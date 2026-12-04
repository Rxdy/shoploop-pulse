"""Scripts Lua (atomiques côté serveur) du PoC.

Pourquoi du Lua plutôt que plusieurs commandes depuis Python ?
Redis exécute un script en un seul bloc : aucune autre commande ne s'intercale. Sans cela,
`INCR` puis `EXPIRE` en deux appels peuvent laisser un compteur SANS expiration si le client
plante entre les deux (fuite de mémoire), et deux clients peuvent dépasser la limite.
"""

# KEYS[1] = cart:{session}   ARGV[1] = product_id   ARGV[2] = TTL en secondes
CART_ADD = """
redis.call('HINCRBY', KEYS[1], ARGV[1], 1)
redis.call('EXPIRE', KEYS[1], ARGV[2])
return redis.call('HGET', KEYS[1], ARGV[1])
"""

# Retire UNE unité. Jamais de quantité <= 0 : à 1 on supprime le champ (et Redis supprime
# la clé quand le hash devient vide). Remove sans add préalable : sans effet, renvoie -1
# (compté comme anomalie par l'appelant). Le TTL est renouvelé : retirer est une activité.
CART_REMOVE = """
local q = tonumber(redis.call('HGET', KEYS[1], ARGV[1]))
if not q then return -1 end
if q <= 1 then redis.call('HDEL', KEYS[1], ARGV[1])
else redis.call('HINCRBY', KEYS[1], ARGV[1], -1) end
if redis.call('EXISTS', KEYS[1]) == 1 then redis.call('EXPIRE', KEYS[1], ARGV[2]) end
return q - 1
"""

# Renouvelle le TTL d'un panier existant sans le modifier (autre activité de la session :
# page_view, search). N'en crée pas : EXPIRE sur une clé absente ne fait rien.
CART_TOUCH = """
return redis.call('EXPIRE', KEYS[1], ARGV[1])
"""

# Limiteur à fenêtre fixe. KEYS[1] = rl:search:{session}:{minute}  ARGV[1] = N  ARGV[2] = durée (s)
# Retourne {autorisé(1/0), compteur après appel}. Le compteur n'est incrémenté que s'il
# reste de la place : une requête refusée ne « consomme » pas de quota.
RATE_LIMIT = """
local n = tonumber(redis.call('GET', KEYS[1]) or '0')
if n >= tonumber(ARGV[1]) then return {0, n} end
n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[2]) end
return {1, n}
"""

# Variante fenêtre glissante (journal dans un ZSET). KEYS[1] = clé ; ARGV = N, fenêtre (ms), now (ms).
# `now` est passé par le client (temps simulable pour la démonstration) ; en production on
# utiliserait redis.call('TIME'). Exacte (pas d'effet de frontière) mais O(N) mémoire par session.
RATE_LIMIT_SLIDING = """
local now = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - tonumber(ARGV[2]))
local n = redis.call('ZCARD', KEYS[1])
if n >= tonumber(ARGV[1]) then return {0, n} end
redis.call('ZADD', KEYS[1], now, now .. ':' .. n)
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return {1, n + 1}
"""
