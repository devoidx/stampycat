import { useEffect, useState } from 'react'
import {
  Button, Checkbox, FormControl, FormLabel, Grid, Heading, Input, Modal, ModalBody, ModalCloseButton,
  ModalContent, ModalFooter, ModalHeader, ModalOverlay, Select, Stack, Switch, Text,
} from '@chakra-ui/react'
import { api } from '../api.js'

const STORAGE_KEY = 'stampycat.pdfOptions.v1'

export const PDF_DEFAULTS = {
  title: '',
  cover: true,
  groupBy: 'album_country',
  includeUnconfirmed: false,
  pageSize: 'a4',
  orientation: 'portrait',
  perRow: 3,
  albumLook: false,
  showRefs: true,
  showCondition: true,
  showQuantity: true,
  includeValues: false,
  showNotes: false,
}

// Remembered per browser. Storage can be unavailable (private mode etc.), so never let it break the dialog.
const load = () => {
  try { return { ...PDF_DEFAULTS, ...JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}') } } catch { return PDF_DEFAULTS }
}
const save = (o) => { try { localStorage.setItem(STORAGE_KEY, JSON.stringify(o)) } catch { /* ignore */ } }

export default function ExportPdfDialog({ isOpen, onClose, albumId, albumName, country }) {
  const [o, setO] = useState(load)
  useEffect(() => { save(o) }, [o])
  const set = (k) => (e) => setO((prev) => ({ ...prev, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))

  const href = api.albumPdfUrl({ albumId, country, ...o, perRow: Number(o.perRow) })
  const scope = [albumName ? `album “${albumName}”` : 'all albums', country || 'all countries'].join(' · ')

  return (
    <Modal isOpen={isOpen} onClose={onClose} size="lg" scrollBehavior="inside">
      <ModalOverlay />
      <ModalContent>
        <ModalHeader>Export PDF album</ModalHeader>
        <ModalCloseButton />
        <ModalBody>
          <Stack spacing={5}>
            <Text fontSize="sm" color="gray.500">Exporting {scope}. Change these with the filters on the album page.</Text>

            <Stack spacing={3}>
              <Heading size="xs" textTransform="uppercase" color="gray.500">Cover &amp; grouping</Heading>
              <FormControl>
                <FormLabel fontSize="sm">Title</FormLabel>
                <Input size="sm" value={o.title} onChange={set('title')} maxLength={120}
                  placeholder={albumName || 'Stamp album'} />
              </FormControl>
              <Grid templateColumns="1fr 1fr" gap={3}>
                <FormControl>
                  <FormLabel fontSize="sm">Group by</FormLabel>
                  <Select size="sm" value={o.groupBy} onChange={set('groupBy')}>
                    <option value="album_country">Album, then country</option>
                    <option value="country">Country only</option>
                  </Select>
                </FormControl>
                <Stack justify="flex-end" spacing={2}>
                  <Checkbox size="sm" isChecked={o.cover} onChange={set('cover')}>Cover page</Checkbox>
                  <Checkbox size="sm" isChecked={o.includeUnconfirmed} onChange={set('includeUnconfirmed')}>
                    Include unidentified items
                  </Checkbox>
                </Stack>
              </Grid>
            </Stack>

            <Stack spacing={3}>
              <Heading size="xs" textTransform="uppercase" color="gray.500">Layout</Heading>
              <Grid templateColumns="repeat(3, 1fr)" gap={3}>
                <FormControl>
                  <FormLabel fontSize="sm">Paper</FormLabel>
                  <Select size="sm" value={o.pageSize} onChange={set('pageSize')}>
                    <option value="a4">A4</option>
                    <option value="letter">US Letter</option>
                  </Select>
                </FormControl>
                <FormControl>
                  <FormLabel fontSize="sm">Orientation</FormLabel>
                  <Select size="sm" value={o.orientation} onChange={set('orientation')}>
                    <option value="portrait">Portrait</option>
                    <option value="landscape">Landscape</option>
                  </Select>
                </FormControl>
                <FormControl>
                  <FormLabel fontSize="sm">Stamps per row</FormLabel>
                  <Select size="sm" value={o.perRow} onChange={set('perRow')}>
                    <option value={2}>2 (large)</option>
                    <option value={3}>3</option>
                    <option value={4}>4</option>
                    <option value={5}>5 (small)</option>
                  </Select>
                </FormControl>
              </Grid>
              <FormControl display="flex" alignItems="center">
                <Switch size="sm" isChecked={o.albumLook} onChange={set('albumLook')} mr={2} />
                <FormLabel fontSize="sm" mb={0}>Album look: a box round each stamp and a border on each page</FormLabel>
              </FormControl>
            </Stack>

            <Stack spacing={2}>
              <Heading size="xs" textTransform="uppercase" color="gray.500">Captions</Heading>
              <Text fontSize="xs" color="gray.500">Title, year and denomination are always shown.</Text>
              <Grid templateColumns="1fr 1fr" gap={2}>
                <Checkbox size="sm" isChecked={o.showRefs} onChange={set('showRefs')}>Catalogue numbers</Checkbox>
                <Checkbox size="sm" isChecked={o.showCondition} onChange={set('showCondition')}>Condition</Checkbox>
                <Checkbox size="sm" isChecked={o.showQuantity} onChange={set('showQuantity')}>Quantity (if more than 1)</Checkbox>
                <Checkbox size="sm" isChecked={o.showNotes} onChange={set('showNotes')}>Notes (shortened)</Checkbox>
                <Checkbox size="sm" isChecked={o.includeValues} onChange={set('includeValues')}>Rough values</Checkbox>
              </Grid>
            </Stack>
          </Stack>
        </ModalBody>
        <ModalFooter gap={2}>
          <Button size="sm" variant="ghost" onClick={() => setO(PDF_DEFAULTS)}>Reset to defaults</Button>
          <Button size="sm" colorScheme="brand" as="a" href={href} onClick={onClose}>Download PDF</Button>
        </ModalFooter>
      </ModalContent>
    </Modal>
  )
}
