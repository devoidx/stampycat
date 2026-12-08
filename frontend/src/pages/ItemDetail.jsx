import { useCallback, useEffect, useState } from 'react'
import {
  Alert, AlertIcon, Badge, Box, Button, Card, CardBody, Divider, Flex, FormControl, FormLabel, Grid,
  Heading, HStack, Image, Input, NumberInput, NumberInputField, Radio, RadioGroup, Select, Spinner,
  Stack, Text, Textarea, useToast, Link,
} from '@chakra-ui/react'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { api, conditionLabel, fmtValue, label } from '../api.js'
import { guideFor } from '../checkGuides.js'
import { CatalogueLookup } from '../components/ColnectLookup.jsx'

const CANT_TELL = "Can't tell"
const UNSURE = /^(unknown|unsure|not sure|can'?t tell|cannot (tell|determine)|unable to (tell|determine)|n\/?a)$/i

// Model options, minus any "unknown"-style option it added itself, plus our own "Can't tell" at the end
const optionsFor = (q) => [...(q.options || []).filter((o) => !UNSURE.test(o.trim())), CANT_TELL]

const EDITABLE = ['country', 'title', 'year', 'denomination', 'condition', 'kind', 'quantity',
  'cancel_notes', 'notes', 'acquired_from', 'acquired_price', 'value_low', 'value_high', 'album_id']

const SOURCE_TAGS = {
  user: { label: 'you', scheme: 'green', tip: 'Entered or corrected by you' },
  model: { label: 'AI', scheme: 'orange', tip: 'Suggested by the vision model; check it' },
  previous: { label: 'match', scheme: 'purple', tip: 'Copied from a stamp you confirmed earlier' },
  colnect: { label: 'Colnect', scheme: 'blue', tip: 'Catalog information courtesy of Colnect, an online collectors community.' },
}

// Fields of the edit form that a candidate can fill in. Only empty fields are filled, so anything
// already on the item (e.g. your earlier corrections) wins over the candidate.
const PREFILL = ['country', 'title', 'year', 'denomination', 'value_low', 'value_high']
const prefillFrom = (own, data) => Object.fromEntries(
  PREFILL.filter((k) => (own[k] === '' || own[k] == null) && data[k] != null && data[k] !== '').map((k) => [k, data[k]]),
)

const normalise = (values) => {
  const out = {}
  for (const [k, v] of Object.entries(values)) {
    if (['year', 'quantity', 'album_id'].includes(k)) out[k] = v === '' || v == null ? null : parseInt(v, 10)
    else if (['acquired_price', 'value_low', 'value_high'].includes(k)) out[k] = v === '' || v == null ? null : parseFloat(v)
    else out[k] = v ?? ''
  }
  return out
}

function SourceTag({ sources, field }) {
  const t = SOURCE_TAGS[(sources || {})[field]]
  if (!t) return null
  return <Badge ml={2} fontSize="0.6em" colorScheme={t.scheme} variant="subtle" title={t.tip}>{t.label}</Badge>
}

function HowToCheck({ question }) {
  const [open, setOpen] = useState(false)
  const g = guideFor(question)
  if (!g) return null
  return (
    <Box mt={1}>
      <Button size="xs" variant="link" colorScheme="blue" onClick={() => setOpen(!open)}>
        {open ? 'Hide' : 'How do I check this?'}
      </Button>
      {open && (
        <Box mt={1} p={2} borderRadius="md" bg="blackAlpha.200" fontSize="xs">
          <Text fontWeight="bold" mb={1}>{g.title}</Text>
          <Stack as="ol" pl={4} spacing={1}>
            {g.steps.map((st, i) => <Text as="li" key={i}>{st}</Text>)}
          </Stack>
        </Box>
      )}
    </Box>
  )
}

function SeriesHint({ c }) {
  // Same printed design as one of your stamps, different colour: tells you the series, not the value
  return (
    <Alert status="info" variant="left-accent" borderRadius="md" alignItems="start">
      <AlertIcon />
      <Box fontSize="sm">
        <Text fontWeight="semibold">Same design as one of your stamps</Text>
        <Text>{c.data.reasoning}</Text>
        <Link as={RouterLink} to={`/items/${c.data.matched_item_id}`} textDecor="underline">
          Open {c.data.title || `item #${c.data.matched_item_id}`}
        </Link>
      </Box>
    </Alert>
  )
}

function Candidate({ c, currency, onConfirm, onUseValue, onTypeValue }) {
  const [answers, setAnswers] = useState({})
  const d = c.data
  const refs = Object.entries(d.catalogue_refs || {})
  return (
    <Card variant="outline">
      <CardBody>
        <Flex justify="space-between" align="start" gap={3}>
          <Box>
            <Text fontWeight="semibold">{d.title}</Text>
            <Text fontSize="sm" color="gray.500">
              {[d.country, d.year].filter(Boolean).join(' · ')}
            </Text>
            {d.denomination && (
              <HStack mt={1} spacing={2}>
                <Text fontSize="lg" fontWeight="bold">{d.denomination}</Text>
                {c.source === 'vision' && !(d.used_hints || {}).denomination && d.value_check?.agree !== false && (
                  <Text fontSize="xs" color={d.value_check?.agree ? 'gray.500' : 'orange.400'}>
                    {d.value_check?.agree
                      ? `Read the same way ${d.value_check.count > 2 ? `${d.value_check.count} times` : 'twice'}; still worth a glance at the stamp`
                      : 'Check this matches the stamp: the AI often misreads small values'}
                  </Text>
                )}
              </HStack>
            )}
            {refs.length > 0 && (
              <HStack mt={1} wrap="wrap">
                {refs.map(([k, v]) => <Badge key={k} variant="outline">{k} {v}</Badge>)}
                {c.source === 'vision' && !d.matched_from &&
                  <Text fontSize="xs" color="orange.400">model-suggested, verify</Text>}
              </HStack>
            )}
          </Box>
          <Stack align="end" spacing={1} flexShrink={0}>
            <Badge colorScheme={c.source === 'local_match' ? 'purple' : 'orange'}
              title={c.source === 'local_match' ? 'Same image as a stamp you have already confirmed'
                : "The AI's suggestion. Its own confidence figures proved unreliable, so they're not shown"}>
              {c.source === 'local_match' ? 'Matches your stamp' : 'AI suggestion'}
            </Badge>
            <Text fontSize="sm">{fmtValue(d.value_low, d.value_high, currency)}</Text>
          </Stack>
        </Flex>
        {c.source === 'vision' && d.value_check?.agree === false && (
          <Alert status="warning" borderRadius="md" mt={2} alignItems="start">
            <AlertIcon />
            <Box fontSize="sm">
              <Text fontWeight="semibold">
                The AI read this value {d.value_check.readings.length} different ways
                {d.value_check.count ? ` in ${d.value_check.count} attempts` : ''}
              </Text>
              <Text>It can't read it reliably. Look at the stamp: pick the right reading, or type it if none is right.</Text>
              <HStack mt={2} wrap="wrap">
                {d.value_check.readings.map((v) => (
                  <Button key={v} size="xs" variant="outline" onClick={() => onUseValue(v)}>Use {v}</Button>
                ))}
                <Button size="xs" colorScheme="orange" onClick={onTypeValue}>None of these: type it</Button>
              </HStack>
            </Box>
          </Alert>
        )}
        {d.reasoning && <Text fontSize="sm" mt={2}>{d.reasoning}</Text>}
        {d.auto_rotated && (
          <Text fontSize="xs" mt={1} color="gray.500">Image was auto-rotated {d.auto_rotated}° to upright.</Text>
        )}
        {d.used_hints && (
          <Text fontSize="xs" mt={1} color="purple.300">
            Using your corrections: {Object.entries(d.used_hints).map(([k, v]) => `${k} ${v}`).join(', ')}
          </Text>
        )}
        {c.questions.length > 0 && (
          <Stack mt={3} spacing={3} borderLeftWidth="3px" borderColor="orange.300" pl={3}>
            <Text fontSize="xs" fontWeight="bold" textTransform="uppercase" color="orange.400">
              The photo can't settle these
            </Text>
            {c.questions.map((q, i) => (
              <Box key={i}>
                <Text fontSize="sm" fontWeight="medium">{q.question}</Text>
                {q.why && <Text fontSize="xs" color="gray.500">{q.why}</Text>}
                <HowToCheck question={q.question} />
                {optionsFor(q).length > 1 ? (
                  <RadioGroup size="sm" mt={1} value={answers[q.question] || ''}
                    onChange={(v) => setAnswers((a) => ({ ...a, [q.question]: v }))}>
                    <HStack wrap="wrap">
                      {optionsFor(q).map((o) => (
                        <Radio key={o} value={o}>{o === CANT_TELL ? <i>{o}</i> : o}</Radio>
                      ))}
                    </HStack>
                  </RadioGroup>
                ) : (
                  <HStack mt={1}>
                    <Input size="sm" value={answers[q.question] || ''}
                      onChange={(e) => setAnswers((a) => ({ ...a, [q.question]: e.target.value }))} />
                    <Button size="sm" variant={answers[q.question] === CANT_TELL ? 'solid' : 'outline'}
                      onClick={() => setAnswers((a) => ({ ...a, [q.question]: CANT_TELL }))}>
                      {CANT_TELL}
                    </Button>
                  </HStack>
                )}
              </Box>
            ))}
          </Stack>
        )}
        <Button mt={3} size="sm" colorScheme="green" onClick={() => onConfirm(c.id, answers)}>
          This is it
        </Button>
      </CardBody>
    </Card>
  )
}

export default function ItemDetail() {
  const { id } = useParams()
  const nav = useNavigate()
  const toast = useToast()
  const [item, setItem] = useState(null)
  const [form, setForm] = useState({})
  // What the form started from: the item's own values, or for an unconfirmed item the top candidate.
  // Only fields that differ from this are sent, so pre-filled AI values never count as yours.
  const [base, setBase] = useState({})
  const [baseCandidate, setBaseCandidate] = useState(null)
  const [meta, setMeta] = useState(null)
  const [albums, setAlbums] = useState([])
  const [activeImg, setActiveImg] = useState(0)

  const load = useCallback(async () => {
    try {
      const i = await api.item(id)
      setItem(i)
      const own = Object.fromEntries(EDITABLE.map((k) => [k, i[k] ?? '']))
      // Once the item has its own country and title (typed, saved, or from Colnect), those win:
      // don't pre-fill from, or confirm against, the AI's suggestion.
      const hasOwnIdentity = Boolean(i.country && i.title)
      const top = i.status !== 'confirmed' && !hasOwnIdentity
        ? i.candidates.find((c) => c.source !== 'design_match') : null
      const start = top ? { ...own, ...prefillFrom(own, top.data) } : own
      setBase(start)
      setBaseCandidate(top ? top.id : null)
      setForm(start)
    } catch (e) { toast({ status: 'error', title: e.message }) }
  }, [id, toast])

  useEffect(() => { load(); api.meta().then(setMeta); api.albums().then(setAlbums) }, [load])
  useEffect(() => {
    if (!item || !['pending', 'identifying'].includes(item.status)) return
    const t = setInterval(load, 2500)
    return () => clearInterval(t)
  }, [item, load])

  if (!item) return <Spinner />

  const run = async (fn, ok) => {
    try { const r = await fn(); if (r) setItem(r); if (ok) toast({ status: 'success', title: ok }); load() } catch (e) {
      toast({ status: 'error', title: e.message })
    }
  }

  // Only the fields you changed from what the form started with
  const changedFields = () => {
    const now = normalise(form), was = normalise(base)
    return Object.fromEntries(Object.entries(now).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(was[k])))
  }

  const save = () => {
    const changes = changedFields()
    if (!Object.keys(changes).length) { toast({ status: 'info', title: 'Nothing changed' }); return }
    run(() => api.patch(item.id, changes), 'Saved')
  }

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  // An upright photo identifies better, so re-identify after rotating the front of an unconfirmed item
  const rotateImage = (image, degrees) => run(async () => {
    const updated = await api.rotate(image.id, degrees)
    if (item.status !== 'confirmed' && image.side === 'front') return api.identify(item.id)
    return updated
  }, item.status !== 'confirmed' && image.side === 'front' ? 'Rotated; identifying again' : 'Rotated')
  const img = item.images[activeImg]

  return (
    <Grid templateColumns={{ base: '1fr', lg: '2fr 3fr' }} gap={8}>
      <Stack>
        <Box bg="blackAlpha.50" borderRadius="md" p={2} textAlign="center">
          {img && <Image src={api.imageUrl(img.id, false, img.v)} maxH="520px" mx="auto" objectFit="contain" alt="" />}
        </Box>
        {item.images.length > 1 && (
          <HStack>
            {item.images.map((im, i) => (
              <Button key={im.id} size="xs" variant={i === activeImg ? 'solid' : 'outline'}
                onClick={() => setActiveImg(i)}>{im.side}</Button>
            ))}
          </HStack>
        )}
        {img && (
          <HStack>
            <Button size="sm" variant="outline" title="Rotate anticlockwise"
              onClick={() => rotateImage(img, 270)}>⟲</Button>
            <Button size="sm" variant="outline" title="Rotate clockwise"
              onClick={() => rotateImage(img, 90)}>⟳</Button>
            <Text fontSize="xs" color="gray.500">Rotating an unconfirmed stamp identifies it again.</Text>
          </HStack>
        )}
        <HStack>
          <Button size="sm" onClick={() => run(() => api.identify(item.id))}
            isDisabled={item.status === 'identifying'}>Re-identify</Button>
          <Button size="sm" variant="ghost" colorScheme="red"
            onClick={async () => { if (confirm('Delete this item and its images?')) { await api.remove(item.id); nav('/') } }}>
            Delete
          </Button>
        </HStack>
      </Stack>

      <Stack spacing={5}>
        <Flex justify="space-between" align="center">
          <Heading size="md">{item.title || `Unidentified ${label(item.kind)}`}</Heading>
          <Badge fontSize="sm">{item.status}</Badge>
        </Flex>

        {item.owned?.count > 0 && (
          <Alert status="success" variant="subtle" borderRadius="md" alignItems="start">
            <AlertIcon />
            <Box fontSize="sm">
              <Text>
                {item.status === 'confirmed' ? 'You also have' : 'Already in your collection:'} <b>{item.owned.count}</b> more
                {' '}of this stamp{item.owned.count > 1 ? '' : ''}
                {item.status === 'confirmed' ? ` (${item.owned.count + Math.max(1, item.quantity || 1)} in total)` : ''}.
              </Text>
              <HStack mt={1} wrap="wrap">
                {item.owned.items.map((o) => (
                  <Link key={o.id} as={RouterLink} to={`/items/${o.id}`} textDecor="underline" fontSize="xs">
                    #{o.id}{o.quantity > 1 ? ` ×${o.quantity}` : ''}{o.condition && o.condition !== 'unknown' ? ` (${conditionLabel(o.condition)})` : ''}
                  </Link>
                ))}
              </HStack>
            </Box>
          </Alert>
        )}
        {item.possible_duplicate_of && (
          <Alert status="info" borderRadius="md"><AlertIcon />
            Looks like the same design as&nbsp;
            <Link as={RouterLink} to={`/items/${item.possible_duplicate_of}`} textDecor="underline">
              item #{item.possible_duplicate_of}
            </Link>. Check for a different variety, or bump quantity there instead.
          </Alert>
        )}
        {item.error && <Alert status="warning" borderRadius="md"><AlertIcon />{item.error}</Alert>}

        {(() => {
          const deg = item.candidates.find((c) => c.data.suggested_rotation)?.data.suggested_rotation
          const front = item.images.find((im) => im.side === 'front') || item.images[0]
          if (!deg || !front) return null
          const how = deg === 180 ? 'upside down' : 'on its side'
          return (
            <Alert status="info" borderRadius="md" flexWrap="wrap" gap={2}>
              <AlertIcon />
              <Text flex="1">The AI thinks this photo is {how}. Rotate it {deg === 270 ? '90° anticlockwise' : deg === 90 ? '90° clockwise' : '180°'}?</Text>
              <HStack>
                <Button size="sm" colorScheme="blue" onClick={() => rotateImage(front, deg)}>Rotate</Button>
                <Button size="sm" variant="ghost" onClick={() => run(() => api.dismissRotation(item.id))}>It's fine</Button>
              </HStack>
            </Alert>
          )
        })()}

        {['pending', 'identifying'].includes(item.status) && (
          <HStack><Spinner size="sm" /><Text>Identifying…</Text></HStack>
        )}

        {item.status !== 'confirmed' && item.candidates.length > 0 && (
          <Stack>
            <Heading size="sm">Candidates</Heading>
            {item.candidates.find((c) => c.data.observations)?.data.observations && (
              <Text fontSize="sm" color="gray.500">
                <b>Model saw:</b> {item.candidates.find((c) => c.data.observations).data.observations}
              </Text>
            )}
            {item.candidates.filter((c) => c.source === 'design_match').map((c) => <SeriesHint key={c.id} c={c} />)}
            {item.candidates.filter((c) => c.source !== 'design_match').map((c) => (
              <Candidate key={c.id} c={c} currency={item.value_currency}
                onConfirm={(cid, answers) => run(() => api.confirm(item.id, { candidate_id: cid, answers }), 'Confirmed')}
                onTypeValue={() => {
                  const el = document.getElementById('denomination-input')
                  if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.focus(); el.select() }
                }}
                onUseValue={(v) => {
                  setForm((f) => ({ ...f, denomination: v }))
                  toast({ status: 'info', title: `Denomination set to ${v}`, description: 'Check the rest below, then Save & confirm.' })
                }} />
            ))}
          </Stack>
        )}

        <Divider />
        {item.status !== 'confirmed' && (
          <CatalogueLookup item={item} country={form.country} year={form.year} denomination={form.denomination}
            colnectEnabled={meta?.colnect_enabled} onApplied={load} />
        )}
        <Heading size="sm">{item.status === 'confirmed' ? 'Details' : (baseCandidate || (item.country && item.title)) ? 'Check and correct' : 'Enter it yourself'}</Heading>
        {baseCandidate && (
          <Text fontSize="xs" color="gray.500">
            Pre-filled from the top suggestion. Change anything that's wrong, then <b>Save & confirm</b>.
            Only the fields you change are recorded as yours.
          </Text>
        )}
        <Grid templateColumns="repeat(2, 1fr)" gap={3}>
          <FormControl><FormLabel fontSize="sm">Country<SourceTag sources={item.field_sources} field="country" /></FormLabel>
            <Input size="sm" list="countries" value={form.country} onChange={set('country')} />
            <datalist id="countries">{meta?.focus_countries.map((c) => <option key={c} value={c} />)}</datalist>
          </FormControl>
          <FormControl><FormLabel fontSize="sm">Year<SourceTag sources={item.field_sources} field="year" /></FormLabel>
            <Input size="sm" type="number" value={form.year} onChange={set('year')} /></FormControl>
          <FormControl gridColumn="span 2"><FormLabel fontSize="sm">Title<SourceTag sources={item.field_sources} field="title" /></FormLabel>
            <Input size="sm" value={form.title} onChange={set('title')} /></FormControl>
          <FormControl><FormLabel fontSize="sm">Denomination<SourceTag sources={item.field_sources} field="denomination" /></FormLabel>
            <Input id="denomination-input" size="sm" value={form.denomination} onChange={set('denomination')} /></FormControl>
          <FormControl><FormLabel fontSize="sm">Kind</FormLabel>
            <Select size="sm" value={form.kind} onChange={set('kind')}>
              {meta?.kinds.map((k) => <option key={k} value={k}>{label(k)}</option>)}</Select></FormControl>
          <FormControl><FormLabel fontSize="sm">Condition<SourceTag sources={item.field_sources} field="condition" /></FormLabel>
            <Select size="sm" value={form.condition} onChange={set('condition')}>
              {meta?.conditions.map((k) => <option key={k} value={k}>{conditionLabel(k)}</option>)}</Select>
            {['unused', 'unknown'].includes(form.condition) && <HowToCheck question="hinge condition" />}
          </FormControl>
          <FormControl><FormLabel fontSize="sm">Quantity</FormLabel>
            <NumberInput size="sm" min={1} value={form.quantity}
              onChange={(v) => setForm((f) => ({ ...f, quantity: v }))}><NumberInputField /></NumberInput></FormControl>
          <FormControl><FormLabel fontSize="sm">Value low ({item.value_currency})<SourceTag sources={item.field_sources} field="value" /></FormLabel>
            <Input size="sm" type="number" step="0.01" value={form.value_low} onChange={set('value_low')} /></FormControl>
          <FormControl><FormLabel fontSize="sm">Value high ({item.value_currency})</FormLabel>
            <Input size="sm" type="number" step="0.01" value={form.value_high} onChange={set('value_high')} /></FormControl>
          <FormControl><FormLabel fontSize="sm">Album</FormLabel>
            <Select size="sm" placeholder="Unfiled" value={form.album_id ?? ''} onChange={set('album_id')}>
              {albums.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></FormControl>
          <FormControl><FormLabel fontSize="sm">Acquired from</FormLabel>
            <Input size="sm" value={form.acquired_from} onChange={set('acquired_from')} /></FormControl>
          <FormControl gridColumn="span 2"><FormLabel fontSize="sm">Postmark / cancel<SourceTag sources={item.field_sources} field="cancel_notes" /></FormLabel>
            <Input size="sm" value={form.cancel_notes} onChange={set('cancel_notes')} /></FormControl>
          <FormControl gridColumn="span 2"><FormLabel fontSize="sm">Notes</FormLabel>
            <Textarea size="sm" rows={4} value={form.notes} onChange={set('notes')} /></FormControl>
        </Grid>
        {Object.keys(item.field_sources || {}).length > 0 && (
          <Text fontSize="xs" color="gray.500">
            Tags show where each value came from: <b>you</b>, <b>AI</b> (check it), or <b>match</b> (an earlier confirmation).
          </Text>
        )}
        {item.catalogue_refs?.Colnect && (
          <Text fontSize="xs" color="gray.500">
            <Link href={`https://colnect.com/en/stamps/stamp/${item.catalogue_refs.Colnect}`} isExternal textDecor="underline">
              View this stamp on Colnect</Link>. {meta?.colnect_attribution}
          </Text>
        )}
        {item.value_source && <Text fontSize="xs" color="gray.500">Value source: {label(item.value_source)}. Interest figure only.</Text>}
        <HStack>
          <Button size="sm" onClick={save}>Save</Button>
          {item.status !== 'confirmed' && (
            <Button size="sm" colorScheme="purple" isDisabled={item.status === 'identifying'}
              title="Saves your edits, then re-runs identification treating country, denomination, year and title as fact"
              onClick={() => run(() => api.identifyWithCorrections(item.id, changedFields()), 'Re-identifying with your corrections')}>
              Re-identify using my corrections
            </Button>
          )}
          {item.status !== 'confirmed' && (
            <Button size="sm" colorScheme="green"
              onClick={() => run(() => api.confirm(item.id, {
                ...(baseCandidate ? { candidate_id: baseCandidate } : {}),
                overrides: changedFields(),
              }), 'Confirmed')}>
              Save & confirm
            </Button>
          )}
        </HStack>
      </Stack>
    </Grid>
  )
}
