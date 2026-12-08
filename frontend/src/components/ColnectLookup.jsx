import { useEffect, useState } from 'react'
import {
  Alert, AlertIcon, Badge, Box, Button, Card, CardBody, Flex, Heading, HStack, Link, Spinner, Stack, Text, useToast,
} from '@chakra-ui/react'
import { api } from '../api.js'
import { termFor } from '../checkGuides.js'

// Look up the stamp in Colnect from the country, year and value in the edit form. Only runs when
// clicked (the Colnect licence allows lookups on the collector's request only), and saves nothing
// until a record is chosen.
function TermNote({ text }) {
  const [open, setOpen] = useState(false)
  const t = termFor(text)
  if (!t) return null
  return (
    <Box fontSize="xs">
      <Button size="xs" variant="link" colorScheme="blue" onClick={() => setOpen(!open)}>{open ? 'Hide' : t.title}</Button>
      {open && (
        <Stack as="ol" pl={4} mt={1} spacing={1} borderRadius="md" bg="blackAlpha.200" p={2}>
          {t.steps.map((st, i) => <Text as="li" key={i} ml={3}>{st}</Text>)}
        </Stack>
      )}
    </Box>
  )
}

// Your own catalogue first (free), then Colnect (uses requests).
function InYourCollection({ item, country, year, denomination, onApplied }) {
  const toast = useToast()
  const [hits, setHits] = useState(null)
  useEffect(() => {
    if (!country) { setHits(null); return }
    const t = setTimeout(() => {
      api.catalogueMatches(item.id, { country, year, denomination }).then(setHits).catch(() => setHits(null))
    }, 400)
    return () => clearTimeout(t)
  }, [item.id, country, year, denomination])
  if (!hits || hits.length === 0) return null
  const use = async (h) => {
    try {
      await api.catalogueApply(item.id, h.entry_id)
      toast({ status: 'success', title: `Set to “${h.title}”`, description: 'Check it, then Save & confirm.' })
      onApplied()
    } catch (e) { toast({ status: 'error', title: e.message }) }
  }
  return (
    <Box borderWidth="1px" borderRadius="md" p={3}>
      <Heading size="xs">In your collection</Heading>
      <Text fontSize="xs" color="gray.500" mb={2}>
        {country}{denomination ? `, ${denomination}` : ''}: stamps you've already confirmed. No Colnect requests used.
      </Text>
      <Stack spacing={2}>
        {hits.map((h) => (
          <Flex key={h.entry_id} justify="space-between" align="center" gap={2} wrap="wrap" fontSize="sm">
            <Box>
              <Text fontWeight="semibold">{h.title}</Text>
              <Text fontSize="xs" color="gray.500">
                {[h.year, h.denomination, Object.entries(h.catalogue_refs || {}).filter(([k]) => k !== 'Colnect').map(([k, v]) => `${k} ${v}`).join(' ')].filter(Boolean).join(' · ')}
                {' · '}you have {h.owned.count}
              </Text>
            </Box>
            <Button size="xs" variant="outline" onClick={() => use(h)}>Same as this one</Button>
          </Flex>
        ))}
      </Stack>
    </Box>
  )
}

export function CatalogueLookup(props) {
  return (
    <Stack spacing={3}>
      <InYourCollection {...props} />
      {props.colnectEnabled && <ColnectLookup {...props} />}
    </Stack>
  )
}

export default function ColnectLookup({ item, country, year, denomination, onApplied }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const [applying, setApplying] = useState(null)

  const ready = country && year
  const lookup = async () => {
    setBusy(true); setResult(null)
    try {
      setResult(await api.colnectLookup(item.id, { country, year: Number(year), denomination: denomination || '' }))
    } catch (e) {
      toast({ status: 'error', title: 'Colnect lookup failed', description: e.message })
    } finally { setBusy(false) }
  }
  const apply = async (v) => {
    setApplying(v.colnect_id)
    try {
      await api.colnectApply(item.id, v.colnect_id)
      toast({ status: 'success', title: 'Colnect details added', description: 'Check them, then Save & confirm.' })
      setResult(null)
      onApplied()
    } catch (e) {
      toast({ status: 'error', title: 'Could not use that record', description: e.message })
    } finally { setApplying(null) }
  }

  return (
    <Box borderWidth="1px" borderRadius="md" p={3}>
      <Flex justify="space-between" align="center" gap={2} wrap="wrap">
        <Box>
          <Heading size="xs">Colnect catalogue</Heading>
          <Text fontSize="xs" color="gray.500">
            {ready ? `Searches ${country}, ${year}${denomination ? `, ${denomination}` : ''}. Fix those fields first if they're wrong.`
              : 'Fill in country and year below first.'}
          </Text>
        </Box>
        <Button size="sm" colorScheme="blue" variant="outline" onClick={lookup} isDisabled={!ready} isLoading={busy}>
          Look up in Colnect
        </Button>
      </Flex>

      {busy && <HStack mt={3}><Spinner size="sm" /><Text fontSize="sm">Asking Colnect…</Text></HStack>}

      {result && (
        <Stack mt={3} spacing={3}>
          {result.incomplete && (
            <Alert status="warning" borderRadius="md" fontSize="sm">
              <AlertIcon />
              {result.incomplete} Don't assume the right printing is in this list yet.
            </Alert>
          )}
          {result.variants.length === 0 ? (
            <Text fontSize="sm">
              No {result.colnect_country} stamps from {year}{denomination ? ` with value ${denomination}` : ''} found.
              Check the year and value, or clear the value to see the whole year.
            </Text>
          ) : (
            <>
              <Text fontSize="sm">
                {result.variants.length} {result.colnect_country} record{result.variants.length > 1 ? 's' : ''} found.
              </Text>
              {result.widened_to_series?.length > 0 && (
                <Text fontSize="xs" color="gray.500">
                  Includes every {denomination} printing of {result.widened_to_series.map((n) => `“${n}”`).join(', ')} in
                  every year, not just {year}: later printings often look identical in a photo.
                </Text>
              )}
              {result.variants.length > 1 && result.differences.length === 0 && (
                <Text fontSize="xs" color="orange.400">
                  Colnect lists no difference between these in the fields StampyCat reads; use View on Colnect to compare.
                </Text>
              )}
              {result.differences.length > 0 && (
                <Box fontSize="sm" borderLeftWidth="3px" borderColor="orange.300" pl={3}>
                  <Text fontWeight="semibold">What tells these apart</Text>
                  {result.differences.map((d) => (
                    <Text key={d.field}><b>{d.label}:</b> {d.options.join(' · ')}</Text>
                  ))}
                  <Text fontSize="xs" color="gray.500">Check these on your stamp to choose.</Text>
                  <TermNote text={result.variants.map((v) => v.series + ' ' + v.name).join(' ')} />
                </Box>
              )}
              {result.variants.map((v) => (
                <Card key={v.colnect_id} variant="outline" size="sm">
                  <CardBody>
                    <Flex justify="space-between" gap={3} wrap="wrap">
                      <Box fontSize="sm">
                        <Text fontWeight="semibold">{v.series || v.name} {v.denomination}</Text>
                        <Text color="gray.500">
                          {[v.colours.join(', '), v.issued, v.emission].filter(Boolean).join(' · ')}
                        </Text>
                        <Text>{[v.watermark && `Watermark: ${v.watermark}`, v.perforation && `Perf: ${v.perforation}`,
                          v.gum && `Gum: ${v.gum}`, v.printing].filter(Boolean).join(' · ')}</Text>
                        <HStack mt={1} wrap="wrap">
                          {Object.entries(v.catalogue_refs).map(([k, c]) => <Badge key={k} variant="outline">{k} {c}</Badge>)}
                        </HStack>
                      </Box>
                      <Stack align="end" spacing={1}>
                        <Button size="xs" colorScheme="blue" isLoading={applying === v.colnect_id}
                          onClick={() => apply(v)}>Use this record</Button>
                        <Link href={v.url} isExternal fontSize="xs" textDecor="underline">View on Colnect</Link>
                      </Stack>
                    </Flex>
                  </CardBody>
                </Card>
              ))}
            </>
          )}
          <Text fontSize="xs" color="gray.500">
            {result.api_calls === 0 ? 'Answered from stored results: no Colnect requests used.'
              : `Used ${result.api_calls} Colnect request${result.api_calls > 1 ? 's' : ''}; results stored for next time.`}
            {` ${result.requests_today} used today.`}
            {' '}<Link href={result.attribution_url} isExternal>{result.attribution}</Link>
          </Text>
        </Stack>
      )}
    </Box>
  )
}
