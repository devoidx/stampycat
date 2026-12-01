import { useEffect, useState, useCallback } from 'react'
import {
  Badge, Box, Button, Card, CardBody, Checkbox, Flex, HStack, Image, Input, Select, SimpleGrid, Stat,
  StatGroup, StatLabel, StatNumber, Text, useToast, Wrap, WrapItem,
} from '@chakra-ui/react'
import { Link as RouterLink } from 'react-router-dom'
import { api, fmtValue, label } from '../api.js'

const STATUS_COLOUR = {
  pending: 'gray', identifying: 'blue', candidates: 'orange', confirmed: 'green', failed: 'red',
}

export default function Collection() {
  const toast = useToast()
  const [items, setItems] = useState([])
  const [albums, setAlbums] = useState([])
  const [stats, setStats] = useState(null)
  const [meta, setMeta] = useState(null)
  const [filters, setFilters] = useState({ album_id: '', country: '', status: '', kind: '', q: '' })
  const [newAlbum, setNewAlbum] = useState('')
  const [pdfValues, setPdfValues] = useState(false)

  const load = useCallback(async () => {
    try {
      const [i, a, s] = await Promise.all([api.items(filters), api.albums(), api.stats()])
      setItems(i); setAlbums(a); setStats(s)
    } catch (e) {
      toast({ status: 'error', title: 'Load failed', description: e.message })
    }
  }, [filters, toast])

  useEffect(() => { api.meta().then(setMeta) }, [])
  useEffect(() => { load() }, [load])

  // Poll while anything is still being identified
  useEffect(() => {
    if (!items.some((i) => i.status === 'identifying' || i.status === 'pending')) return
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [items, load])

  const set = (k) => (e) => setFilters((f) => ({ ...f, [k]: e.target.value }))

  const addAlbum = async () => {
    if (!newAlbum.trim()) return
    try { await api.createAlbum(newAlbum.trim()); setNewAlbum(''); load() } catch (e) {
      toast({ status: 'error', title: e.message })
    }
  }

  const countries = stats ? Object.keys(stats.by_country).sort() : []

  return (
    <Box>
      {stats && (
        <StatGroup mb={6} borderWidth="1px" borderRadius="md" p={4}>
          <Stat><StatLabel>Items</StatLabel><StatNumber>{stats.items}</StatNumber></Stat>
          <Stat><StatLabel>Confirmed</StatLabel><StatNumber>{stats.confirmed}</StatNumber></Stat>
          <Stat><StatLabel>To review</StatLabel><StatNumber>{stats.pending}</StatNumber></Stat>
          <Stat>
            <StatLabel>Rough value (confirmed)</StatLabel>
            <StatNumber fontSize="xl">{fmtValue(stats.value_low, stats.value_high, stats.currency)}</StatNumber>
          </Stat>
        </StatGroup>
      )}

      <Wrap mb={4} spacing={2}>
        <WrapItem>
          <Select size="sm" placeholder="All albums" value={filters.album_id} onChange={set('album_id')} w="44">
            {albums.map((a) => <option key={a.id} value={a.id}>{a.name} ({a.item_count})</option>)}
          </Select>
        </WrapItem>
        <WrapItem>
          <Select size="sm" placeholder="All countries" value={filters.country} onChange={set('country')} w="44">
            {countries.map((c) => <option key={c} value={c}>{c}</option>)}
          </Select>
        </WrapItem>
        <WrapItem>
          <Select size="sm" placeholder="Any status" value={filters.status} onChange={set('status')} w="36">
            {Object.keys(STATUS_COLOUR).map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        </WrapItem>
        <WrapItem>
          <Select size="sm" placeholder="Any kind" value={filters.kind} onChange={set('kind')} w="44">
            {meta?.kinds.map((k) => <option key={k} value={k}>{label(k)}</option>)}
          </Select>
        </WrapItem>
        <WrapItem>
          <Input size="sm" placeholder="Search title / notes" value={filters.q} onChange={set('q')} w="56" />
        </WrapItem>
        <WrapItem>
          <HStack borderWidth="1px" borderRadius="md" px={2} py={1}>
            <Button size="sm" as="a" colorScheme="brand" variant="outline"
              href={api.albumPdfUrl({ albumId: filters.album_id, country: filters.country, includeValues: pdfValues })}
              title="Printable album of confirmed items, using the album and country filters">
              Export PDF
            </Button>
            <Checkbox size="sm" isChecked={pdfValues} onChange={(e) => setPdfValues(e.target.checked)}>
              with values
            </Checkbox>
          </HStack>
        </WrapItem>
        <WrapItem>
          <HStack>
            <Input size="sm" placeholder="New album name" value={newAlbum} w="44"
              onChange={(e) => setNewAlbum(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && addAlbum()} />
            <Button size="sm" onClick={addAlbum}>Create</Button>
          </HStack>
        </WrapItem>
      </Wrap>

      {items.length === 0 ? (
        <Flex direction="column" align="center" py={16} gap={3}>
          <Text color="gray.500">Nothing here yet.</Text>
          <Button as={RouterLink} to="/upload" colorScheme="brand">Add your first items</Button>
        </Flex>
      ) : (
        <SimpleGrid columns={{ base: 2, sm: 3, md: 4, lg: 6 }} spacing={4}>
          {items.map((i) => (
            <Card key={i.id} as={RouterLink} to={`/items/${i.id}`} variant="outline" overflow="hidden"
              _hover={{ shadow: 'md' }}>
              <Box bg="blackAlpha.50" h="160px" display="flex" alignItems="center" justifyContent="center">
                {i.thumb_image_id && (
                  <Image src={api.imageUrl(i.thumb_image_id, true, i.thumb_v)} maxH="150px" objectFit="contain" alt="" />
                )}
              </Box>
              <CardBody p={2}>
                <Text fontSize="sm" fontWeight="semibold" noOfLines={2}>
                  {i.title || <Text as="span" color="gray.500">Unidentified {label(i.kind)}</Text>}
                </Text>
                <Text fontSize="xs" color="gray.500">
                  {[i.country, i.year, i.denomination].filter(Boolean).join(' · ')}
                </Text>
                <HStack mt={1} justify="space-between">
                  <Badge colorScheme={STATUS_COLOUR[i.status]}>{i.status}</Badge>
                  <Text fontSize="xs">{fmtValue(i.value_low, i.value_high, i.value_currency)}</Text>
                </HStack>
              </CardBody>
            </Card>
          ))}
        </SimpleGrid>
      )}
    </Box>
  )
}
